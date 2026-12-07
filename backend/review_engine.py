"""
ChessReview Engine Module.
Performs game analysis, move classification, centipawn loss evaluation,
opening detection, and coach commentary generation using Stockfish.
"""

import base64
import io
import json
import math
import os
from typing import Any, Dict, Generator, List, Optional

import chess
import chess.engine
import chess.pgn
import chess.polyglot
import matplotlib.pyplot as plt

from config import settings
from logger import logger

# ----------------- Configuration Defaults -----------------
ENGINE_PATH: str = settings.STOCKFISH_PATH
OPENINGS_JSON_PATH: str = settings.OPENINGS_JSON_PATH

MIN_OPENING_PLIES: int = settings.MIN_OPENING_PLIES
DEFAULT_DEPTH: int = settings.DEFAULT_DEPTH
DEFAULT_MULTIPV: int = settings.DEFAULT_MULTIPV
BRILLIANT_CP_GAP: int = settings.BRILLIANT_CP_GAP
CP_LOSS_CAP: int = settings.CP_LOSS_CAP

# ----------------- Load Openings JSON (Cached In-Memory) -----------------
_OPENINGS_DB: Dict[str, str] = {}
try:
    if os.path.exists(OPENINGS_JSON_PATH):
        with open(OPENINGS_JSON_PATH, "r", encoding="utf-8") as f:
            _OPENINGS_DB = json.load(f)
        logger.info(f"Successfully loaded {len(_OPENINGS_DB)} chess opening positions from {OPENINGS_JSON_PATH}")
    else:
        logger.warning(f"Openings file not found at {OPENINGS_JSON_PATH}. Opening detection will be disabled.")
except Exception as exc:
    logger.error(f"Failed to load openings from {OPENINGS_JSON_PATH}: {exc}")
    _OPENINGS_DB = {}


# ----------------- Analysis Helpers -----------------
def material_count(board: chess.Board) -> int:
    """Calculates piece material balance from White's perspective."""
    values = {
        chess.PAWN: 1,
        chess.KNIGHT: 3,
        chess.BISHOP: 3,
        chess.ROOK: 5,
        chess.QUEEN: 9,
    }
    score = 0
    for piece_type, value in values.items():
        score += len(board.pieces(piece_type, chess.WHITE)) * value
        score -= len(board.pieces(piece_type, chess.BLACK)) * value
    return score


def cp_loss_to_accuracy(cp_loss: int) -> float:
    """Maps centipawn loss to a smooth accuracy percentage [0.0 - 100.0]."""
    capped_loss = min(cp_loss, CP_LOSS_CAP)
    accuracy = 100.0 - (capped_loss / 5.0)
    return max(0.0, min(100.0, accuracy))


def average(lst: List[float]) -> float:
    """Computes arithmetic mean with a default fallback of 100.0 for empty lists."""
    return sum(lst) / len(lst) if lst else 100.0


def eval_to_bar(score: Optional[chess.engine.PovScore]) -> float:
    """
    Normalizes a chess.engine score into an evaluation bar float in [-1.0, +1.0].
    Positive indicates White advantage; negative indicates Black advantage.
    """
    if score is None:
        return 0.0
    if score.is_mate():
        # Mate score positive: White has forced mate; Mate score negative: Black has forced mate
        mate_moves = score.mate()
        if mate_moves is not None:
            return 1.0 if mate_moves >= 0 else -1.0
        return 1.0
    cp = score.score(mate_score=100000)
    if cp is None:
        return 0.0
    cp = max(-1000, min(1000, cp))
    return cp / 1000.0


# ----------------- Move Classification -----------------
def _score_for_side(
    score: Optional[chess.engine.Score], side: chess.Color
) -> Optional[chess.engine.Score]:
    """Return an engine score from ``side``'s point of view.

    The review loop passes white-relative ``Score`` objects, while callers may
    also pass python-chess ``PovScore`` objects. Accepting both keeps the public
    classifier helper convenient for tests and existing integrations.
    """
    if score is None:
        return None
    try:
        if hasattr(score, "pov"):
            return score.pov(side)  # type: ignore[union-attr]
        return score if side == chess.WHITE else -score
    except Exception:
        return None


def _score_cp_for_side(
    score: Optional[chess.engine.Score], side: chess.Color
) -> Optional[int]:
    relative = _score_for_side(score, side)
    if relative is None or relative.is_mate():
        return None
    try:
        value = relative.score()
        return int(value) if value is not None else None
    except Exception:
        return None


def _mate_for_side(
    score: Optional[chess.engine.Score], side: chess.Color
) -> Optional[int]:
    relative = _score_for_side(score, side)
    if relative is None:
        return None
    try:
        return relative.mate()
    except Exception:
        return None


def _expected_points_from_cp(cp: int) -> float:
    """WintrChess's sigmoid expected-points curve, evaluated in centipawns."""
    bounded_cp = max(-10000, min(10000, cp))
    return 1.0 / (1.0 + math.exp(-0.0035 * bounded_cp))


def expected_points_loss(
    score_before: Optional[chess.engine.Score],
    score_after: Optional[chess.engine.Score],
    side: chess.Color,
) -> Optional[float]:
    """Expected-points lost by ``side`` between the best root and played move.

    Mate scores are represented as certain win/loss for this calculation. Mate
    distance is handled separately by ``classify_move`` so delaying mate is
    not hidden by that certainty.
    """
    before = _score_for_side(score_before, side)
    after = _score_for_side(score_after, side)
    if before is None or after is None:
        return None

    def points(score: chess.engine.Score) -> float:
        if score.is_mate():
            mate = score.mate()
            return 1.0 if mate is not None and mate > 0 else 0.0
        cp = score.score()
        return _expected_points_from_cp(int(cp or 0))

    return max(0.0, points(before) - points(after))


def _cp_loss_from_scores(
    score_before: Optional[chess.engine.Score],
    score_after: Optional[chess.engine.Score],
    side: chess.Color,
) -> int:
    """Return non-negative mover-relative CP loss without penalizing gains."""
    before_cp = _score_cp_for_side(score_before, side)
    after_cp = _score_cp_for_side(score_after, side)
    if before_cp is not None and after_cp is not None:
        return min(CP_LOSS_CAP, max(0, before_cp - after_cp))

    before_mate = _mate_for_side(score_before, side)
    after_mate = _mate_for_side(score_after, side)
    if before_mate is not None and before_mate > 0:
        if after_mate is None or after_mate <= 0:
            return CP_LOSS_CAP
        return min(CP_LOSS_CAP, max(0, after_mate - before_mate) * 100)
    if before_mate is not None and before_mate < 0 and after_mate is not None and after_mate < 0:
        # A defender loses when the opponent's forced mate gets closer.
        return min(CP_LOSS_CAP, max(0, abs(before_mate) - abs(after_mate)) * 100)
    if after_mate is not None and after_mate < 0:
        return CP_LOSS_CAP
    return 0


_PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}


def _material_for_side(board: chess.Board, side: chess.Color) -> int:
    value = 0
    for piece_type, piece_value in _PIECE_VALUES.items():
        value += len(board.pieces(piece_type, side)) * piece_value
        value -= len(board.pieces(piece_type, not side)) * piece_value
    return value


def _captured_square(board: chess.Board, move: chess.Move) -> int:
    """Find the victim square, including the off-destination en-passant pawn."""
    if board.is_en_passant(move):
        return move.to_square - 8 if board.turn == chess.WHITE else move.to_square + 8
    return move.to_square


def _capture_result(board: chess.Board, move: chess.Move, side: chess.Color) -> int:
    """Best immediate material result for ``side`` after a specific capture."""
    baseline = _material_for_side(board, side)
    after_capture = board.copy(stack=False)
    after_capture.push(move)
    best_result = _material_for_side(after_capture, side)

    # An immediate legal recapture is enough to rule out a free piece. This is
    # intentionally a quick material exchange check, not a full SEE search.
    for reply in list(after_capture.legal_moves):
        if not after_capture.is_capture(reply) or reply.to_square != move.to_square:
            continue
        after_reply = after_capture.copy(stack=False)
        after_reply.push(reply)
        best_result = max(best_result, _material_for_side(after_reply, side))
    return best_result - baseline


def _capture_wins_free_material(
    board: chess.Board, victim_square: int, side: chess.Color
) -> bool:
    """Whether the victim could have been won at a positive material margin."""
    for candidate in list(board.legal_moves):
        if not board.is_capture(candidate):
            continue
        if _captured_square(board, candidate) != victim_square:
            continue
        if _capture_result(board, candidate, side) > 0:
            return True
    return False


def _hanging_piece_risks(
    board: chess.Board, side: chess.Color
) -> Dict[int, int]:
    """Find newly capturable non-pawn pieces worth at least two pawns.

    The opposing side must actually have a legal capture, and an immediate
    recapture is included in the material result. A capture that permits mate
    in one is treated as poisoned and therefore is not sacrifice evidence.
    """
    risks: Dict[int, int] = {}
    if board.is_game_over():
        return risks
    captures = [
        move for move in list(board.legal_moves)
        if board.is_capture(move)
    ]
    for square, piece in board.piece_map().items():
        if piece.color != side or piece.piece_type not in (
            chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN
        ):
            continue
        for capture in captures:
            if _captured_square(board, capture) != square:
                continue
            swing = _capture_result(board, capture, not side)
            if swing < 2:
                continue

            after_capture = board.copy(stack=False)
            after_capture.push(capture)
            if after_capture.is_game_over():
                continue

            # Do not call a piece a sacrifice if accepting it allows mate in
            # one; that is a poisoned offer rather than material investment.
            allows_mate = False
            for reply in list(after_capture.legal_moves):
                test = after_capture.copy(stack=False)
                test.push(reply)
                if test.is_checkmate():
                    allows_mate = True
                    break
            if allows_mate:
                continue
            risks[square] = min(_PIECE_VALUES[piece.piece_type], swing)
            break
    return risks


def _is_voluntary_sound_sacrifice(
    move: chess.Move,
    board_before: Optional[chess.Board],
    board_after: Optional[chess.Board],
    side: chess.Color,
) -> bool:
    """Conservative Brilliant heuristic based on a real hanging piece.

    This avoids treating a large MultiPV gap or a raw material-count change as
    proof of brilliance. The move must voluntarily create a new, sound piece
    offer; promotions and moves made while in check are excluded.
    """
    if (
        board_before is None
        or board_after is None
        or board_before.is_check()
        or move.promotion is not None
    ):
        return False

    previous_attacked = {
        square
        for square, piece in board_before.piece_map().items()
        if piece.color == side
        and piece.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
        and board_before.attackers(not side, square)
    }
    after_risks = _hanging_piece_risks(board_after, side)
    for square, at_risk in after_risks.items():
        piece = board_after.piece_at(square)
        previous_piece = board_before.piece_at(square)
        is_new_piece_or_threat = (
            square == move.to_square
            or previous_piece != piece
            or square not in previous_attacked
        )
        if square == move.to_square and board_before.attackers(not side, move.from_square):
            # Do not reward moving a piece that was already under attack to a
            # different attacked square; that is not a new voluntary investment.
            continue
        if is_new_piece_or_threat and at_risk >= 2:
            return True
    return False


def _critical_move_candidate(
    move: chess.Move,
    board_before: Optional[chess.Board],
    score_after: Optional[chess.engine.Score],
    second_score: Optional[chess.engine.Score],
    side: chess.Color,
) -> bool:
    """Shared gate for Great and Brilliant: voluntary and still sound."""
    if board_before is None or board_before.is_check() or move.promotion == chess.QUEEN:
        return False
    if len(list(board_before.legal_moves)) <= 1:
        return False

    after_cp = _score_cp_for_side(score_after, side)
    after_mate = _mate_for_side(score_after, side)
    if after_mate is None and (after_cp is None or after_cp < 0):
        return False
    if after_mate is not None and after_mate <= 0:
        return False

    second_cp = _score_cp_for_side(second_score, side)
    second_mate = _mate_for_side(second_score, side)
    # The alternative already wins by seven pawns (or has a winning mate), so
    # finding this move is not critical to maintaining the game result.
    if second_mate is not None and second_mate > 0:
        return False
    if second_cp is not None and second_cp >= 700:
        return False
    if second_score is None and after_cp is not None and after_cp >= 700:
        return False
    if second_score is None and after_mate is not None and after_mate > 0:
        return False
    return True


def _is_critical_best_move(
    move: chess.Move,
    best_move: Optional[chess.Move],
    board_before: Optional[chess.Board],
    score_before: Optional[chess.engine.Score],
    score_after: Optional[chess.engine.Score],
    best_score: Optional[chess.engine.Score],
    second_score: Optional[chess.engine.Score],
    side: chess.Color,
) -> bool:
    if (
        board_before is None
        or best_move is None
        or move != best_move
        or second_score is None
        or not _critical_move_candidate(
            move, board_before, score_after, second_score, side
        )
    ):
        return False

    before_mate = _mate_for_side(score_before, side)
    if before_mate is not None and before_mate > 0:
        return False  # Finding a forced mate is not a critical comeback move.

    if board_before.is_capture(move):
        victim_square = _captured_square(board_before, move)
        if _capture_wins_free_material(board_before, victim_square, side):
            return False

    best_points = _score_expected_points(best_score, side)
    second_points = _score_expected_points(second_score, side)
    return (
        best_points is not None
        and second_points is not None
        and best_points - second_points >= 0.10
    )


def _score_expected_points(
    score: Optional[chess.engine.Score], side: chess.Color
) -> Optional[float]:
    relative = _score_for_side(score, side)
    if relative is None:
        return None
    if relative.is_mate():
        mate = relative.mate()
        return 1.0 if mate is not None and mate > 0 else 0.0
    cp = relative.score()
    return _expected_points_from_cp(int(cp or 0))


def _classify_mate_distance(
    score_before: Optional[chess.engine.Score],
    score_after: Optional[chess.engine.Score],
    side: chess.Color,
) -> Optional[str]:
    before = _mate_for_side(score_before, side)
    after = _mate_for_side(score_after, side)
    if before is None or after is None or before == 0 or after == 0:
        return None
    if before > 0 and after < 0:
        return "Missed Mate"
    if before < 0 and after > 0:
        return "Best"  # The move escaped a forced loss and found a win.
    if (before > 0) != (after > 0):
        return None

    # The winning side wants to shorten mate; the losing side wants to extend
    # it. Mate scores are from the mover's perspective here.
    distance_loss = (
        after - before if before > 0
        else abs(before) - abs(after)
    )
    distance_loss = max(0, distance_loss)
    if distance_loss == 0:
        return "Best"  # Preserving mate or extending an unavoidable mate is best.
    if distance_loss < 2:
        return "Excellent"
    if distance_loss < 7:
        return "Good"
    return "Inaccuracy"


def classify_move(
    move: chess.Move,
    best_move: Optional[chess.Move],
    score_before: Optional[chess.engine.Score],
    score_after: Optional[chess.engine.Score],
    cp_loss: int,
    material_before: int,
    material_after: int,
    best_score: Optional[chess.engine.Score] = None,
    second_score: Optional[chess.engine.Score] = None,
    brilliant_cp_gap: int = BRILLIANT_CP_GAP,
    board_before: Optional[chess.Board] = None,
    board_after: Optional[chess.Board] = None,
    legal_move_count: Optional[int] = None,
    previous_win_percent_loss: Optional[float] = None,
    is_book_move: bool = False,
) -> str:
    """
    Classify with expected-points loss and tactical context.

    The first seven parameters retain the project's original call contract.
    Optional board and state inputs enable Forced, Theory, Miss, Great and
    Brilliant classifications without changing the review response schema.
    """
    del brilliant_cp_gap  # Kept for compatibility; a raw MultiPV gap is not brilliance evidence.
    side = (
        board_before.turn
        if board_before is not None
        else getattr(score_before, "turn", chess.WHITE)
    )

    if legal_move_count is None and board_before is not None:
        legal_move_count = board_before.legal_moves.count()
    if legal_move_count == 1:
        return "Forced"
    if is_book_move:
        return "Theory"
    if board_after is not None and board_after.is_checkmate():
        return "Best"

    before_mate = _mate_for_side(score_before, side)
    after_mate = _mate_for_side(score_after, side)
    if score_after is not None and before_mate is not None and before_mate > 0 and (
        after_mate is None or after_mate <= 0
    ):
        return "Missed Mate"

    mate_label = _classify_mate_distance(score_before, score_after, side)
    if mate_label is not None and mate_label != "Best":
        return mate_label

    point_loss = expected_points_loss(score_before, score_after, side)
    if (
        previous_win_percent_loss is not None
        and previous_win_percent_loss >= 0.10
        and point_loss is not None
        and point_loss >= previous_win_percent_loss * 0.70
        and point_loss < previous_win_percent_loss * 1.40
    ):
        return "Miss"

    before_cp = _score_cp_for_side(score_before, side)
    after_cp = _score_cp_for_side(score_after, side)
    # Keep the legacy missed-win class for clients already using it, but make
    # the threshold mover-relative (the old code silently assumed White).
    if before_cp is not None and after_cp is not None:
        if before_cp > 500 and after_cp < 200:
            return "Missed Win"

    is_best = best_move is not None and move == best_move
    if is_best:
        if _critical_move_candidate(
            move, board_before, score_after, second_score, side
        ):
            if _is_voluntary_sound_sacrifice(move, board_before, board_after, side):
                return "Brilliant"
            if _is_critical_best_move(
                move,
                best_move,
                board_before,
                score_before,
                score_after,
                best_score,
                second_score,
                side,
            ):
                return "Great"
        return "Best"

    if point_loss is None:
        # Compatibility path for callers that only have centipawn loss.
        if cp_loss <= 20:
            return "Excellent"
        if cp_loss <= 50:
            return "Good"
        if cp_loss <= 100:
            return "Inaccuracy"
        if cp_loss <= 300:
            return "Mistake"
        return "Blunder"

    # WintrChess game-review Expected Points bands; its "Okay" maps to the
    # existing ChessReview label "Good".
    if point_loss < 0.01:
        return "Best"
    if point_loss < 0.045:
        return "Excellent"
    if point_loss < 0.08:
        return "Good"
    if point_loss < 0.12:
        return "Inaccuracy"
    if point_loss < 0.22:
        return "Mistake"
    return "Blunder"


def get_coach_comment(
    label: str,
    played_san: str,
    best_san: str,
    cp_loss: int,
    side: str,
) -> str:
    """Generates tailored virtual coach commentary for the played move."""
    comments = {
        "Brilliant": "You saw your chance for a brilliant move and you took it! Incredible vision.",
        "Great": "That was a great move! You are playing with high precision.",
        "Best": f"{played_san} is the best move in this position. Keep it up!",
        "Excellent": "An excellent move. You're maintaining a strong position.",
        "Good": "A good solid move.",
        "Inaccuracy": f"This is an inaccuracy. {best_san} was better.",
        "Mistake": f"That move was a mistake. You gave up some advantage. {best_san} was the best move.",
        "Blunder": f"You blundered. This move loses significant material or advantage. You should have played {best_san}.",
        "Missed Mate": f"You missed a forced checkmate! {best_san} would have led to mate.",
        "Missed Win": f"You missed a chance to win cleanly. {best_san} was the winning continuation.",
        "Miss": f"Your opponent left a winning chance, but {best_san} was the way to capitalize.",
        "Forced": "Only one legal move was available.",
        "Theory": "Book move following opening theory.",
    }
    return comments.get(label, "Interesting move.")


# ----------------- Core Batch Review Function -----------------
def review_game(
    pgn_text: str,
    engine_path: str = ENGINE_PATH,
    depth: int = DEFAULT_DEPTH,
    return_eval_graph_image: bool = False,
    multipv: int = DEFAULT_MULTIPV,
) -> Dict[str, Any]:
    """
    Parses a PGN string and evaluates every move using Stockfish.
    Returns complete analysis results including accuracies, classifications, and eval graph.
    """
    pgn_io = io.StringIO(pgn_text)
    try:
        game = chess.pgn.read_game(pgn_io)
    except Exception as exc:
        logger.error(f"Failed to parse PGN: {exc}")
        return {"error": f"Could not parse PGN: {exc}"}

    if game is None:
        return {"error": "No game found in PGN text."}

    board = game.board()

    # Launch engine process
    try:
        engine = chess.engine.SimpleEngine.popen_uci(engine_path)
    except Exception as exc:
        logger.error(f"Could not initialize Stockfish engine at '{engine_path}': {exc}")
        return {"error": f"Could not start engine at '{engine_path}': {exc}"}

    results: Dict[str, Any] = {
        "moves": [],
        "opening": None,
        "white_accuracy": None,
        "black_accuracy": None,
        "eval_graph": [],
    }

    move_no = 1
    ply_count = 0
    played_moves_san: List[str] = []
    current_opening: Optional[str] = None
    previous_win_percent_loss: Optional[float] = None

    white_accuracies: List[float] = []
    black_accuracies: List[float] = []
    eval_graph: List[float] = []

    try:
        for move in game.mainline_moves():
            side = "W" if board.turn == chess.WHITE else "B"
            board_before = board.copy(stack=False)
            mover_color = board.turn
            material_before = material_count(board)
            san_played_raw = board.san(move)
            played_moves_san.append(san_played_raw)

            cp_loss = 0
            san_best = "-"
            label = "Unknown"
            best_move = None
            best_score = None
            second_score = None

            # MultiPV analysis for top lines
            try:
                infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=multipv)
            except Exception:
                infos = None

            if isinstance(infos, list) and len(infos) > 0:
                top_info = infos[0]
                pv = top_info.get("pv")
                if pv and len(pv) > 0:
                    best_move = pv[0]
                else:
                    try:
                        best_move = engine.play(board, chess.engine.Limit(depth=depth)).move
                    except Exception:
                        best_move = None

                try:
                    score_obj = top_info.get("score")
                    best_score = score_obj.white() if score_obj is not None else None
                except Exception:
                    best_score = None

                try:
                    if len(infos) > 1 and infos[1].get("score") is not None:
                        second_score = infos[1].get("score").white()
                except Exception:
                    second_score = None
            else:
                try:
                    best_move = engine.play(board, chess.engine.Limit(depth=depth)).move
                except Exception:
                    best_move = None

            try:
                san_best = board.san(best_move) if best_move else "-"
            except Exception:
                san_best = "-"

            # The MultiPV top line already contains the root evaluation. Reuse
            # it so move ranking and the loss calculation share one snapshot.
            score_before = best_score
            if score_before is None:
                info_before = engine.analyse(board, chess.engine.Limit(depth=depth))
                score_before = info_before.get("score")
                if score_before is not None:
                    score_before = score_before.white()

            # Execute move on internal board
            board.push(move)
            material_after = material_count(board)

            # Analyze after move
            info_after = engine.analyse(board, chess.engine.Limit(depth=depth))
            score_after = info_after.get("score")
            if score_after is not None:
                score_after = score_after.white()

            # Calculate evaluation bar
            eval_bar = eval_to_bar(score_after)
            eval_graph.append(eval_bar)

            # CP loss is mover-relative and one-sided: an improvement is zero
            # loss, and Black is evaluated from Black's perspective too.
            cp_loss = _cp_loss_from_scores(score_before, score_after, mover_color)

            current_fen_key = board.board_fen()
            is_book_move = current_fen_key in _OPENINGS_DB
            if is_book_move:
                current_opening = _OPENINGS_DB[current_fen_key]

            label = classify_move(
                move,
                best_move,
                score_before,
                score_after,
                cp_loss,
                material_before,
                material_after,
                best_score=best_score,
                second_score=second_score,
                brilliant_cp_gap=BRILLIANT_CP_GAP,
                board_before=board_before,
                board_after=board,
                legal_move_count=board_before.legal_moves.count(),
                previous_win_percent_loss=previous_win_percent_loss,
                is_book_move=is_book_move,
            )

            if is_book_move:
                cp_loss = 0

            previous_win_percent_loss = (
                None
                if is_book_move or board_before.legal_moves.count() == 1
                else expected_points_loss(score_before, score_after, mover_color)
            )

            # Accuracy accumulation
            if label != "Theory":
                move_acc = cp_loss_to_accuracy(cp_loss)
                if side == "W":
                    white_accuracies.append(move_acc)
                else:
                    black_accuracies.append(move_acc)

            entry = {
                "ply": ply_count + 1,
                "move_no": move_no,
                "side": side,
                "played_san": san_played_raw,
                "best_san": san_best,
                "is_book_move": label == "Theory",
                "cp_loss": cp_loss,
                "label": label,
                "coach_comment": get_coach_comment(label, san_played_raw, san_best, cp_loss, side),
                "eval": eval_graph[-1] if eval_graph else 0.0,
                "opening": current_opening,
            }
            results["moves"].append(entry)

            if side == "B":
                move_no += 1
            ply_count += 1

        # Final aggregate calculations
        results["opening"] = current_opening
        results["white_accuracy"] = round(average(white_accuracies), 2)
        results["black_accuracy"] = round(average(black_accuracies), 2)
        results["eval_graph"] = eval_graph

        # Optional server-side plot rendering
        if return_eval_graph_image:
            try:
                fig, ax = plt.subplots(figsize=(10, 4))
                moves_x = list(range(1, len(eval_graph) + 1))
                ax.plot(moves_x, eval_graph, linewidth=2)
                ax.axhline(0, linestyle="--", linewidth=1)
                ax.set_xlabel("Move (ply)")
                ax.set_ylabel("Evaluation (White + / Black -)")
                ax.set_title("Game Evaluation Over Time")
                ax.set_ylim(-1.05, 1.05)
                plt.tight_layout()
                buf = io.BytesIO()
                plt.savefig(buf, format="png")
                plt.close(fig)
                buf.seek(0)
                results["eval_graph_image_base64"] = base64.b64encode(buf.read()).decode("ascii")
            except Exception as plot_err:
                logger.warning(f"Failed to generate eval graph plot: {plot_err}")
                results["eval_graph_image_base64"] = None

    except Exception as exc:
        logger.error(f"Error analyzing game: {exc}", exc_info=True)
        try:
            engine.quit()
        except Exception:
            pass
        return {"error": f"Error analyzing game: {exc}"}

    finally:
        try:
            engine.quit()
        except Exception:
            pass

    return results


# ----------------- Streaming Review Generator -----------------
def review_game_stream(
    pgn_text: str,
    engine_path: str = ENGINE_PATH,
    depth: int = DEFAULT_DEPTH,
    multipv: int = DEFAULT_MULTIPV,
) -> Generator[str, None, None]:
    """
    Generator that yields JSON lines for real-time progress:
    {"type": "init", "total_ply": N, "players": {...}}
    {"type": "progress", "ply": i, "cur_move": "e4", "percent": 5.5}
    {"type": "complete", "data": {...}}
    """
    pgn_io = io.StringIO(pgn_text)
    try:
        game = chess.pgn.read_game(pgn_io)
    except Exception as exc:
        logger.error(f"Stream PGN parse error: {exc}")
        yield json.dumps({"error": f"Could not parse PGN: {exc}"}) + "\n"
        return

    if game is None:
        yield json.dumps({"error": "No game found in PGN text."}) + "\n"
        return

    board = game.board()

    try:
        engine = chess.engine.SimpleEngine.popen_uci(engine_path)
    except Exception as exc:
        logger.error(f"Could not start Stockfish stream engine: {exc}")
        yield json.dumps({"error": f"Could not start engine: {exc}"}) + "\n"
        return

    # Count total plies
    total_ply = sum(1 for _ in game.mainline_moves())
    headers = game.headers
    white_name = headers.get("White", "White")
    black_name = headers.get("Black", "Black")

    yield json.dumps({
        "type": "init",
        "total_ply": total_ply,
        "players": {"white": white_name, "black": black_name},
    }) + "\n"

    results: Dict[str, Any] = {
        "moves": [],
        "opening": None,
        "white_accuracy": None,
        "black_accuracy": None,
        "eval_graph": [],
        "players": {"white": white_name, "black": black_name},
    }

    move_no = 1
    ply_count = 0
    played_moves_san: List[str] = []
    current_opening: Optional[str] = None
    previous_win_percent_loss: Optional[float] = None

    white_accuracies: List[float] = []
    black_accuracies: List[float] = []
    eval_graph: List[float] = []

    try:
        for move in game.mainline_moves():
            side = "W" if board.turn == chess.WHITE else "B"
            board_before = board.copy(stack=False)
            mover_color = board.turn
            material_before = material_count(board)
            san_played_raw = board.san(move)
            played_moves_san.append(san_played_raw)

            # Emit incremental progress event
            pct = round(((ply_count) / max(total_ply, 1)) * 100, 1)
            yield json.dumps({
                "type": "progress",
                "ply": ply_count + 1,
                "cur_move": san_played_raw,
                "percent": pct,
            }) + "\n"

            cp_loss = 0
            san_best = "-"
            label = "Unknown"
            best_move = None
            best_score = None
            second_score = None

            try:
                infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=multipv)
            except Exception:
                infos = None

            if isinstance(infos, list) and len(infos) > 0:
                top_info = infos[0]
                pv = top_info.get("pv")
                if pv and len(pv) > 0:
                    best_move = pv[0]
                else:
                    try:
                        best_move = engine.play(board, chess.engine.Limit(depth=depth)).move
                    except Exception:
                        best_move = None

                try:
                    score_obj = top_info.get("score")
                    best_score = score_obj.white() if score_obj is not None else None
                except Exception:
                    best_score = None

                try:
                    if len(infos) > 1 and infos[1].get("score") is not None:
                        second_score = infos[1].get("score").white()
                except Exception:
                    second_score = None
            else:
                try:
                    best_move = engine.play(board, chess.engine.Limit(depth=depth)).move
                except Exception:
                    best_move = None

            try:
                san_best = board.san(best_move) if best_move else "-"
            except Exception:
                san_best = "-"

            # Reuse the root MultiPV evaluation when available so the loss and
            # best-move comparison are based on the same search snapshot.
            score_before = best_score
            if score_before is None:
                info_before = engine.analyse(board, chess.engine.Limit(depth=depth))
                score_before = info_before.get("score")
                if score_before is not None:
                    score_before = score_before.white()

            # Push move
            board.push(move)
            material_after = material_count(board)

            # Analyze position after move
            info_after = engine.analyse(board, chess.engine.Limit(depth=depth))
            score_after = info_after.get("score")
            if score_after is not None:
                score_after = score_after.white()

            # Evaluation bar calculation
            eval_bar = eval_to_bar(score_after)
            eval_graph.append(eval_bar)

            cp_loss = _cp_loss_from_scores(score_before, score_after, mover_color)

            current_fen_key = board.board_fen()
            is_book_move = current_fen_key in _OPENINGS_DB
            if is_book_move:
                current_opening = _OPENINGS_DB[current_fen_key]

            label = classify_move(
                move,
                best_move,
                score_before,
                score_after,
                cp_loss,
                material_before,
                material_after,
                best_score=best_score,
                second_score=second_score,
                brilliant_cp_gap=BRILLIANT_CP_GAP,
                board_before=board_before,
                board_after=board,
                legal_move_count=board_before.legal_moves.count(),
                previous_win_percent_loss=previous_win_percent_loss,
                is_book_move=is_book_move,
            )

            if is_book_move:
                cp_loss = 0

            previous_win_percent_loss = (
                None
                if is_book_move or board_before.legal_moves.count() == 1
                else expected_points_loss(score_before, score_after, mover_color)
            )

            if label != "Theory":
                move_acc = cp_loss_to_accuracy(cp_loss)
                if side == "W":
                    white_accuracies.append(move_acc)
                else:
                    black_accuracies.append(move_acc)

            entry = {
                "ply": ply_count + 1,
                "move_no": move_no,
                "side": side,
                "played_san": san_played_raw,
                "best_san": san_best,
                "is_book_move": label == "Theory",
                "cp_loss": cp_loss,
                "label": label,
                "coach_comment": get_coach_comment(label, san_played_raw, san_best, cp_loss, side),
                "eval": eval_graph[-1] if eval_graph else 0.0,
                "opening": current_opening,
            }
            results["moves"].append(entry)

            if side == "B":
                move_no += 1
            ply_count += 1

        # Finalize results
        results["opening"] = current_opening
        results["white_accuracy"] = round(average(white_accuracies), 2)
        results["black_accuracy"] = round(average(black_accuracies), 2)
        results["eval_graph"] = eval_graph

        yield json.dumps({"type": "complete", "data": results}) + "\n"

    except Exception as exc:
        logger.error(f"Error in stream analysis loop: {exc}", exc_info=True)
        yield json.dumps({"error": f"Error in analysis loop: {exc}"}) + "\n"

    finally:
        try:
            engine.quit()
        except Exception:
            pass
