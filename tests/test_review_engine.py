"""
Unit Tests for ChessReview Analytical Engine, Move Classification,
Centipawn Evaluation, and Coach Commentary.
"""

import chess

from review_engine import (
    _captured_square,
    _cp_loss_from_scores,
    average,
    classify_move,
    cp_loss_to_accuracy,
    eval_to_bar,
    get_coach_comment,
    material_count,
)


def test_material_count_initial_position():
    """Starting chess position must have an equal material count of 0."""
    board = chess.Board()
    assert material_count(board) == 0


def test_material_count_advantage():
    """Board where White captures Black's queen must reflect +9 material advantage."""
    board = chess.Board(
        "rnb1kbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    )  # Black queen removed
    assert material_count(board) == 9


def test_cp_loss_to_accuracy_mapping():
    """Verify conversion of centipawn loss into standard accuracy percentages."""
    # Zero loss = 100% precision
    assert cp_loss_to_accuracy(0) == 100.0

    # 100 cp loss = 100 - (100 / 5) = 80% accuracy
    assert cp_loss_to_accuracy(100) == 80.0

    # 500 cp loss = 100 - (500 / 5) = 0% accuracy
    assert cp_loss_to_accuracy(500) == 0.0

    # Massive blunders (>1000) are capped to 1000 cp loss and return 0.0
    assert cp_loss_to_accuracy(2500) == 0.0


def test_average_function():
    """Tests arithmetic mean calculation with fallback for empty lists."""
    assert average([100.0, 80.0, 60.0]) == 80.0
    assert average([]) == 100.0


def test_eval_to_bar_none():
    """None score must produce a neutral 0.0 evaluation bar."""
    assert eval_to_bar(None) == 0.0


def test_classify_move_thresholds():
    """Verify move taxonomy tiers based on centipawn loss and move choices."""
    dummy_move = chess.Move.from_uci("e2e4")
    best_move = chess.Move.from_uci("e2e4")
    suboptimal_move = chess.Move.from_uci("a2a3")

    # Played move matches engine's best choice
    assert (
        classify_move(
            move=dummy_move,
            best_move=best_move,
            score_before=None,
            score_after=None,
            cp_loss=0,
            material_before=0,
            material_after=0,
        )
        == "Best"
    )

    # Played move deviates from best move: evaluate centipawn loss
    assert (
        classify_move(
            move=suboptimal_move,
            best_move=best_move,
            score_before=None,
            score_after=None,
            cp_loss=15,
            material_before=0,
            material_after=0,
        )
        == "Excellent"
    )

    assert (
        classify_move(
            move=suboptimal_move,
            best_move=best_move,
            score_before=None,
            score_after=None,
            cp_loss=45,
            material_before=0,
            material_after=0,
        )
        == "Good"
    )

    assert (
        classify_move(
            move=suboptimal_move,
            best_move=best_move,
            score_before=None,
            score_after=None,
            cp_loss=90,
            material_before=0,
            material_after=0,
        )
        == "Inaccuracy"
    )

    assert (
        classify_move(
            move=suboptimal_move,
            best_move=best_move,
            score_before=None,
            score_after=None,
            cp_loss=220,
            material_before=0,
            material_after=0,
        )
        == "Mistake"
    )

    assert (
        classify_move(
            move=suboptimal_move,
            best_move=best_move,
            score_before=None,
            score_after=None,
            cp_loss=450,
            material_before=0,
            material_after=0,
        )
        == "Blunder"
    )


def _white_score(cp):
    return chess.engine.Cp(cp)


def test_expected_points_classifications():
    """Classify non-best moves by mover-relative expected-points loss."""
    move = chess.Move.from_uci("e2e4")
    best_move = chess.Move.from_uci("d2d4")
    cases = [
        (-10, "Best"),
        (-34, "Excellent"),
        (-68, "Good"),
        (-114, "Inaccuracy"),
        (-201, "Mistake"),
        (-314, "Blunder"),
    ]

    for after_cp, expected_label in cases:
        assert (
            classify_move(
                move,
                best_move,
                _white_score(0),
                _white_score(after_cp),
                cp_loss=abs(after_cp),
                material_before=0,
                material_after=0,
            )
            == expected_label
        )


def test_forced_and_theory_precedence():
    move = chess.Move.from_uci("e2e4")
    forced = classify_move(move, None, None, None, 900, 0, 0, legal_move_count=1)
    book = classify_move(move, None, None, None, 900, 0, 0, is_book_move=True)
    forced_book = classify_move(
        move, None, None, None, 900, 0, 0, legal_move_count=1, is_book_move=True
    )
    assert forced == "Forced"
    assert book == "Theory"
    assert forced_book == "Forced"


def test_checkmate_move_is_best_and_losing_a_forced_mate_is_missed_mate():
    mate_move = chess.Move.from_uci("f7g7")
    before = chess.Board("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1")
    after = before.copy()
    after.push(mate_move)
    assert after.is_checkmate()
    assert (
        classify_move(
            mate_move,
            None,
            _white_score(500),
            chess.engine.Mate(0),
            0,
            0,
            0,
            board_before=before,
            board_after=after,
        )
        == "Best"
    )

    assert (
        classify_move(
            chess.Move.from_uci("f7e8"),
            chess.Move.from_uci("f7g7"),
            chess.engine.Mate(3),
            _white_score(-100),
            1000,
            0,
            0,
        )
        == "Missed Mate"
    )

    # A forced mate against the mover is not a missed win. The move escaped
    # the mate horizon in this synthetic evaluation and should not get Missed Mate.
    assert (
        classify_move(
            chess.Move.from_uci("e2e4"),
            chess.Move.from_uci("d2d4"),
            chess.engine.Mate(-3),
            _white_score(-100),
            0,
            0,
            0,
        )
        == "Best"
    )


def test_mate_in_n_distance_is_not_flattened_to_a_zero_loss():
    move = chess.Move.from_uci("e2e4")
    assert (
        classify_move(
            move,
            chess.Move.from_uci("d2d4"),
            chess.engine.Mate(2),
            chess.engine.Mate(4),
            200,
            0,
            0,
        )
        == "Good"
    )

    # A defender is penalized when the forced mate gets closer, but preserving
    # or extending the unavoidable mate is not treated as a new mistake.
    assert (
        classify_move(
            move,
            chess.Move.from_uci("d2d4"),
            chess.engine.Mate(-3),
            chess.engine.Mate(-2),
            100,
            0,
            0,
        )
        == "Excellent"
    )
    assert (
        classify_move(
            move,
            chess.Move.from_uci("d2d4"),
            chess.engine.Mate(-3),
            chess.engine.Mate(-5),
            0,
            0,
            0,
        )
        == "Best"
    )


def test_miss_uses_the_previous_opponents_error():
    move = chess.Move.from_uci("e2e4")
    assert (
        classify_move(
            move,
            chess.Move.from_uci("d2d4"),
            _white_score(0),
            _white_score(-137),
            137,
            0,
            0,
            previous_win_percent_loss=0.15,
        )
        == "Miss"
    )


def test_missed_win_threshold_is_relative_to_black_too():
    move = chess.Move.from_uci("b8c6")
    before = chess.Board("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1")
    assert (
        classify_move(
            move,
            chess.Move.from_uci("g8f6"),
            _white_score(-800),
            _white_score(0),
            800,
            0,
            0,
            board_before=before,
        )
        == "Missed Win"
    )


def test_great_requires_a_critical_best_move():
    board = chess.Board()
    move = chess.Move.from_uci("e2e4")
    after = board.copy()
    after.push(move)
    assert (
        classify_move(
            move,
            move,
            _white_score(800),
            _white_score(200),
            600,
            0,
            0,
            best_score=_white_score(800),
            second_score=_white_score(-800),
            board_before=board,
            board_after=after,
        )
        == "Great"
    )


def test_brilliant_requires_a_sound_new_piece_offer_not_a_multipv_gap_alone():
    board = chess.Board("r6k/8/8/8/8/8/8/3QK3 w - - 0 1")
    move = chess.Move.from_uci("d1a4")
    after = board.copy()
    after.push(move)
    assert (
        classify_move(
            move,
            move,
            _white_score(100),
            _white_score(300),
            0,
            4,
            4,
            best_score=_white_score(300),
            second_score=_white_score(-200),
            board_before=board,
            board_after=after,
            brilliant_cp_gap=1,
        )
        == "Brilliant"
    )

    # Mirror the sacrifice for Black to ensure material/evaluation signs are
    # handled from the mover's point of view.
    black_board = chess.Board("3qk3/8/8/8/8/8/8/R6K b - - 0 1")
    black_move = chess.Move.from_uci("d8a5")
    black_after = black_board.copy()
    black_after.push(black_move)
    assert (
        classify_move(
            black_move,
            black_move,
            _white_score(-100),
            _white_score(-300),
            0,
            4,
            4,
            best_score=_white_score(-300),
            second_score=_white_score(200),
            board_before=black_board,
            board_after=black_after,
        )
        == "Brilliant"
    )

    # The old raw-gap shortcut would have called this brilliant despite there
    # being no sacrifice; it now remains Great at most.
    start = chess.Board()
    ordinary = chess.Move.from_uci("e2e4")
    ordinary_after = start.copy()
    ordinary_after.push(ordinary)
    assert (
        classify_move(
            ordinary,
            ordinary,
            _white_score(100),
            _white_score(150),
            0,
            0,
            0,
            best_score=_white_score(1000),
            second_score=_white_score(-1000),
            board_before=start,
            board_after=ordinary_after,
            brilliant_cp_gap=1,
        )
        == "Great"
    )


def test_free_capture_is_not_a_great_move():
    board = chess.Board("q6k/8/8/8/8/8/8/R3K3 w - - 0 1")
    move = chess.Move.from_uci("a1a8")
    assert move in board.legal_moves
    after = board.copy()
    after.push(move)
    assert (
        classify_move(
            move,
            move,
            _white_score(100),
            _white_score(300),
            0,
            0,
            0,
            best_score=_white_score(300),
            second_score=_white_score(-300),
            board_before=board,
            board_after=after,
        )
        == "Best"
    )


def test_castling_en_passant_and_promotion_stay_ordinary_best_moves():
    castle_board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    castle = chess.Move.from_uci("e1g1")
    assert castle in castle_board.legal_moves
    castle_after = castle_board.copy()
    castle_after.push(castle)
    assert (
        classify_move(
            castle,
            castle,
            _white_score(100),
            _white_score(100),
            0,
            0,
            0,
            board_before=castle_board,
            board_after=castle_after,
        )
        == "Best"
    )

    ep_board = chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2")
    en_passant = chess.Move.from_uci("e5d6")
    assert ep_board.is_en_passant(en_passant)
    assert _captured_square(ep_board, en_passant) == chess.D5
    ep_after = ep_board.copy()
    ep_after.push(en_passant)
    assert (
        classify_move(
            en_passant,
            en_passant,
            _white_score(100),
            _white_score(100),
            0,
            0,
            0,
            best_score=_white_score(100),
            second_score=_white_score(-100),
            board_before=ep_board,
            board_after=ep_after,
        )
        == "Best"
    )

    promotion_board = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1")
    promotion = chess.Move.from_uci("a7a8q")
    promotion_after = promotion_board.copy()
    promotion_after.push(promotion)
    assert (
        classify_move(
            promotion,
            promotion,
            _white_score(100),
            _white_score(300),
            0,
            0,
            0,
            best_score=_white_score(300),
            second_score=_white_score(-300),
            board_before=promotion_board,
            board_after=promotion_after,
        )
        == "Best"
    )


def test_cp_loss_is_mover_relative_and_never_uses_absolute_delta():
    assert _cp_loss_from_scores(_white_score(0), _white_score(100), chess.WHITE) == 0
    assert _cp_loss_from_scores(_white_score(0), _white_score(100), chess.BLACK) == 100


def test_coach_comments():
    """Verify coach feedback strings are non-empty and tailored to classification."""
    for label in [
        "Brilliant",
        "Great",
        "Best",
        "Excellent",
        "Good",
        "Inaccuracy",
        "Mistake",
        "Blunder",
        "Miss",
        "Missed Win",
        "Missed Mate",
        "Theory",
        "Forced",
    ]:
        comment = get_coach_comment(label, "e4", "e4", 0, "W")
        assert isinstance(comment, str)
        assert len(comment) > 5
