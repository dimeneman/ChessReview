import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chessboard } from "react-chessboard";

import { CUSTOM_PIECES } from "./CustomPieces";
import {
  compareFenAndRenderedPieces,
  fenPieceToPieceCode,
  fenToPieceMap,
  isCapturedPieceRender,
} from "./chessBoardPosition";
import { getClassificationStyle } from "../utils/moveClassifications";

const MOVE_ANIMATION_DURATION = 240;
const DEFAULT_DARK_SQUARE_STYLE = { backgroundColor: "#769656" };
const DEFAULT_LIGHT_SQUARE_STYLE = { backgroundColor: "#eeeed2" };
const MemoizedReactChessboard = memo(Chessboard);
const samePiecePlacement = (leftFen, rightFen) =>
  JSON.stringify(fenToPieceMap(leftFen)) === JSON.stringify(fenToPieceMap(rightFen));
const getReducedMotionPreference = () =>
  typeof window !== "undefined" &&
  typeof window.matchMedia === "function" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const CASTLE_TRANSITIONS = [
  { kingFrom: "e1", kingTo: "g1", rookFrom: "h1", rookTo: "f1", king: "K", rook: "R" },
  { kingFrom: "e1", kingTo: "c1", rookFrom: "a1", rookTo: "d1", king: "K", rook: "R" },
  { kingFrom: "e8", kingTo: "g8", rookFrom: "h8", rookTo: "f8", king: "k", rook: "r" },
  { kingFrom: "e8", kingTo: "c8", rookFrom: "a8", rookTo: "d8", king: "k", rook: "r" },
];

const getChangedSquares = (from, to) =>
  [...new Set([...Object.keys(from), ...Object.keys(to)])]
    .filter((square) => from[square] !== to[square]);

const isSingleMoveTransition = (fromFen, toFen) => {
  const from = fenToPieceMap(fromFen);
  const to = fenToPieceMap(toFen);
  const squares = getChangedSquares(from, to);

  if (squares.length >= 2 && squares.length <= 3) return true;
  if (squares.length !== 4) return false;

  return CASTLE_TRANSITIONS.some((castle) => {
    const castleSquares = [castle.kingFrom, castle.kingTo, castle.rookFrom, castle.rookTo];
    if (!castleSquares.every((square) => squares.includes(square))) return false;

    const movedForward =
      from[castle.kingFrom] === castle.king &&
      from[castle.rookFrom] === castle.rook &&
      to[castle.kingFrom] === undefined &&
      to[castle.rookFrom] === undefined &&
      to[castle.kingTo] === castle.king &&
      to[castle.rookTo] === castle.rook;
    const movedBackward =
      to[castle.kingFrom] === castle.king &&
      to[castle.rookFrom] === castle.rook &&
      from[castle.kingFrom] === undefined &&
      from[castle.rookFrom] === undefined &&
      from[castle.kingTo] === castle.king &&
      from[castle.rookTo] === castle.rook;

    return movedForward || movedBackward;
  });
};

const shouldFadeCapturedPiece = (from, to, position) => {
  const capturedSquare = position.captureSquare;
  if (!capturedSquare || (position.animationDuration === 0 && !position.manualDrop)) return false;

  const changedSquares = getChangedSquares(from, to);
  const capturedBefore = from[capturedSquare];
  const capturedAfter = to[capturedSquare];
  const targetSquare = position.lastMoveSquares[1];
  const movingPieceBefore = from[position.lastMoveSquares[0]];

  if (
    changedSquares.length === 2 &&
    capturedSquare === targetSquare &&
    capturedBefore &&
    capturedAfter &&
    movingPieceBefore &&
    !to[position.lastMoveSquares[0]] &&
    (movingPieceBefore === movingPieceBefore.toUpperCase()) ===
      (capturedAfter === capturedAfter.toUpperCase()) &&
    (capturedBefore === capturedBefore.toUpperCase()) !==
      (capturedAfter === capturedAfter.toUpperCase())
  ) {
    return true;
  }

  return Boolean(
    changedSquares.length === 3 &&
      capturedBefore?.toLowerCase() === "p" &&
      !capturedAfter &&
      capturedSquare !== targetSquare &&
      movingPieceBefore?.toLowerCase() === "p" &&
      (movingPieceBefore === movingPieceBefore.toUpperCase()) !==
        (capturedBefore === capturedBefore.toUpperCase()) &&
      !to[position.lastMoveSquares[0]] &&
      to[targetSquare]?.toLowerCase() === "p" &&
      (movingPieceBefore === movingPieceBefore.toUpperCase()) ===
        (to[targetSquare] === to[targetSquare].toUpperCase()),
  );
};

function ChessBoard({
  fen,
  lastMoveSquares = [],
  arrows = [],
  lastMoveLabel = null,
  captureSquare = null,
  captureAnimationId = 0,
  gameRef,
  onMoveAttempt,
  lightSquareStyle,
  darkSquareStyle,
  orientation = "white",
}) {
  const [visibleLabel, setVisibleLabel] = useState(null);
  const [boardWidth, setBoardWidth] = useState(600);
  const [selectedSquare, setSelectedSquare] = useState(null);
  const [possibleMoves, setPossibleMoves] = useState([]);
  const [finishedCaptureId, setFinishedCaptureId] = useState(null);
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(getReducedMotionPreference);
  const containerRef = useRef(null);
  const initialPosition = {
    fen,
    lastMoveSquares,
    captureSquare,
    captureAnimationId,
    animationDuration: MOVE_ANIMATION_DURATION,
    manualDrop: false,
  };
  const [boardPosition, setBoardPosition] = useState(initialPosition);
  const [previousFen, setPreviousFen] = useState(fen);
  const boardPositionRef = useRef(initialPosition);
  const requestedFenRef = useRef(fen);
  const animationQueueRef = useRef([]);
  const isAnimatingRef = useRef(false);
  const activeFromFenRef = useRef(null);
  const animationTimerRef = useRef(null);
  const manualPositionRef = useRef(false);

  const previousPosition = useMemo(
    () => fenToPieceMap(previousFen),
    [previousFen],
  );
  const currentPosition = useMemo(() => fenToPieceMap(boardPosition.fen), [boardPosition.fen]);

  const updatePossibleMoves = useCallback((nextMoves) => {
    setPossibleMoves((currentMoves) => {
      if (
        currentMoves.length === nextMoves.length &&
        currentMoves.every((move, index) =>
          move.to === nextMoves[index].to && move.isCapture === nextMoves[index].isCapture,
        )
      ) {
        return currentMoves;
      }
      return nextMoves;
    });
  }, []);

  useEffect(() => {
    if (fen === requestedFenRef.current) return;
    requestedFenRef.current = fen;

    const position = {
      fen,
      lastMoveSquares,
      captureSquare,
      captureAnimationId,
      manualDrop: false,
    };
    setSelectedSquare(null);
    setPossibleMoves([]);

    if (manualPositionRef.current) {
      manualPositionRef.current = false;
      animationQueueRef.current = [];
      if (animationTimerRef.current) clearTimeout(animationTimerRef.current);
      animationTimerRef.current = null;
      isAnimatingRef.current = false;
      activeFromFenRef.current = null;
      setPreviousFen(boardPositionRef.current.fen);
      const nextPosition = { ...position, animationDuration: 0, manualDrop: true };
      boardPositionRef.current = nextPosition;
      setBoardPosition(nextPosition);
      setSelectedSquare(null);
      setPossibleMoves([]);
      return;
    }

    if (isAnimatingRef.current) {
      const queue = animationQueueRef.current;
      const activeFen = boardPositionRef.current.fen;
      const queuedIndex = queue.findIndex((queued) => queued.fen === fen);

      if (fen === activeFen) {
        animationQueueRef.current = [];
        return;
      }
      if (queuedIndex >= 0) {
        animationQueueRef.current = [...queue.slice(0, queuedIndex), position];
        return;
      }
      if (fen === activeFromFenRef.current) {
        animationQueueRef.current = [position];
        return;
      }

      animationQueueRef.current = [...queue, position];
      return;
    }

    const startPosition = (next) => {
      const duration = !prefersReducedMotion &&
        isSingleMoveTransition(boardPositionRef.current.fen, next.fen)
        ? MOVE_ANIMATION_DURATION
        : 0;
      const nextPosition = { ...next, animationDuration: duration, manualDrop: false };

      if (next.fen === boardPositionRef.current.fen) {
        boardPositionRef.current = nextPosition;
        setBoardPosition(nextPosition);
        return;
      }

      const previousFen = boardPositionRef.current.fen;
      setPreviousFen(previousFen);
      activeFromFenRef.current = previousFen;
      boardPositionRef.current = nextPosition;
      setBoardPosition(nextPosition);
      setSelectedSquare(null);
      setPossibleMoves([]);
      isAnimatingRef.current = true;
      animationTimerRef.current = setTimeout(() => {
        isAnimatingRef.current = false;
        activeFromFenRef.current = null;
        animationTimerRef.current = null;
        const queued = animationQueueRef.current.shift();
        if (queued) startPosition(queued);
      }, duration === 0 ? 16 : duration + 24);
    };

    startPosition(position);
  }, [captureAnimationId, captureSquare, fen, lastMoveSquares, prefersReducedMotion]);

  useEffect(() => () => {
    if (animationTimerRef.current) clearTimeout(animationTimerRef.current);
  }, []);

  // Compare settled React Chessboard piece nodes to the authoritative chess.js
  // position. Checking visibility as well as presence catches pieces retained
  // in the DOM but hidden by a stale capture animation class.
  useEffect(() => {
    if (!import.meta.env.DEV) return undefined;

    let timer;
    let attempts = 0;
    let cancelled = false;

    const verifyRenderedPosition = () => {
      if (cancelled) return;

      const boardFen = boardPositionRef.current.fen;
      const isSettled =
        !isAnimatingRef.current && samePiecePlacement(boardFen, fen);

      if (!isSettled && attempts < 200) {
        attempts += 1;
        timer = setTimeout(verifyRenderedPosition, 50);
        return;
      }

      const gameFen = gameRef?.current?.fen?.() ?? fen;
      const renderedPieces = Array.from(
        containerRef.current?.querySelectorAll("[data-piece]") ?? [],
        (element) => {
          const captureElement = element.querySelector(".chess-piece-capture");
          const pieceStyle = window.getComputedStyle(element);
          const captureStyle = captureElement && window.getComputedStyle(captureElement);
          return {
            square: element.closest("[data-square]")?.getAttribute("data-square"),
            piece: element.getAttribute("data-piece"),
            visible:
              pieceStyle.display !== "none" &&
              pieceStyle.visibility !== "hidden" &&
              Number(pieceStyle.opacity) > 0.01 &&
              (!captureStyle || Number(captureStyle.opacity) > 0.01),
          };
        },
      );
      const comparison = compareFenAndRenderedPieces(gameFen, renderedPieces);
      const gameMatchesProp = samePiecePlacement(gameFen, fen);
      const boardMatchesProp = samePiecePlacement(boardFen, fen);

      console.assert(
        comparison.matches && gameMatchesProp && boardMatchesProp,
        "[ChessBoard] rendered pieces differ from the chess.js position",
        {
          gameFen,
          propFen: fen,
          boardFen,
          ...comparison,
        },
      );
    };

    timer = setTimeout(verifyRenderedPosition, MOVE_ANIMATION_DURATION + 50);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [boardPosition.fen, fen, gameRef]);

  useEffect(() => {
    setVisibleLabel(null);

    if (!lastMoveLabel) return undefined;

    const timer = setTimeout(
      () => setVisibleLabel(lastMoveLabel),
      boardPosition.animationDuration + 80,
    );
    return () => clearTimeout(timer);
  }, [boardPosition.animationDuration, boardPosition.fen, lastMoveLabel]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    const observer = new ResizeObserver(([entry]) => {
      if (entry?.contentRect) {
        setBoardWidth(Math.min(Math.round(entry.contentRect.width), 600));
      }
    });

    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const mediaQuery = typeof window !== "undefined" && window.matchMedia
      ? window.matchMedia("(prefers-reduced-motion: reduce)")
      : null;
    if (!mediaQuery) return undefined;

    const updatePreference = (event) => setPrefersReducedMotion(event.matches);
    setPrefersReducedMotion(mediaQuery.matches);
    mediaQuery.addEventListener?.("change", updatePreference);
    return () => mediaQuery.removeEventListener?.("change", updatePreference);
  }, []);

  const isCaptureToFade = shouldFadeCapturedPiece(
    previousPosition,
    currentPosition,
    boardPosition,
  );

  // Promotions are handled by the app's existing promotion modal. The board also
  // uses this predicate to pair the pawn on its source square with its new piece
  // when replaying or navigating to a promoted position.
  const isPromotionAnimation = useCallback(
    (sourceSquare, targetSquare, piece) => {
      if (
        boardPosition.lastMoveSquares[0] !== sourceSquare ||
        boardPosition.lastMoveSquares[1] !== targetSquare ||
        !currentPosition[targetSquare] ||
        currentPosition[sourceSquare]
      ) {
        return false;
      }

      const isWhitePawn = piece === "wP";
      const isBlackPawn = piece === "bP";
      const targetRank = isWhitePawn ? "8" : isBlackPawn ? "1" : null;
      const promotedPiece = currentPosition[targetSquare];

      return Boolean(
        targetRank &&
          targetSquare[1] === targetRank &&
          promotedPiece.toLowerCase() !== "p" &&
          (isWhitePawn
            ? promotedPiece === promotedPiece.toUpperCase()
            : promotedPiece === promotedPiece.toLowerCase()),
      );
    },
    [boardPosition.lastMoveSquares, currentPosition],
  );

  const customPieces = useMemo(() => {
    // The destination square changes from victim to capturer; only the victim
    // should keep the capture fade class while React Chessboard finishes moving.
    const capturedPieceCode = fenPieceToPieceCode(
      previousPosition[boardPosition.captureSquare],
    );

    return Object.fromEntries(
      Object.entries(CUSTOM_PIECES).map(([pieceCode, renderPiece]) => [
        pieceCode,
        ({ squareWidth, square }) => {
          const fadeCapturedPiece = isCapturedPieceRender({
            isCaptureToFade,
            manualDrop: boardPosition.manualDrop,
            square,
            captureSquare: boardPosition.captureSquare,
            pieceCode,
            capturedPieceCode,
          });
          return (
            <div
              key={fadeCapturedPiece ? `capture-${boardPosition.captureAnimationId}` : `${pieceCode}-${square}`}
              className={fadeCapturedPiece ? "chess-piece-capture" : undefined}
              style={{
                width: squareWidth,
                height: squareWidth,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                pointerEvents: fadeCapturedPiece ? "none" : undefined,
              }}
            >
              {renderPiece({ squareWidth })}
            </div>
          );
        },
      ]),
    );
  }, [
    boardPosition.captureAnimationId,
    boardPosition.captureSquare,
    boardPosition.manualDrop,
    isCaptureToFade,
    previousPosition,
  ]);

  const handlePieceDrop = useCallback(
    (sourceSquare, targetSquare) => {
      setSelectedSquare(null);
      updatePossibleMoves([]);
      manualPositionRef.current = true;
      const accepted = onMoveAttempt(sourceSquare, targetSquare);
      if (!accepted) manualPositionRef.current = false;
      return accepted;
    },
    [onMoveAttempt, updatePossibleMoves],
  );
  const handleSquareClick = useCallback((square) => {
    if (isAnimatingRef.current) return;

    if (selectedSquare) {
      const isLegalDestination = gameRef.current.moves({
        square: selectedSquare,
        verbose: true,
      }).some((move) => move.to === square);
      if (isLegalDestination) {
        onMoveAttempt(selectedSquare, square);
        setSelectedSquare(null);
        updatePossibleMoves([]);
        return;
      }
    }

    const piece = gameRef.current.get(square);
    if (piece && piece.color === gameRef.current.turn()) {
      if (selectedSquare === square) {
        setSelectedSquare(null);
        updatePossibleMoves([]);
      } else {
        setSelectedSquare(square);
        const moves = gameRef.current.moves({ square, verbose: true });
        updatePossibleMoves(moves.map((move) => ({
          to: move.to,
          isCapture: move.flags.includes("c") || move.flags.includes("e"),
        })));
      }
    } else {
      setSelectedSquare(null);
      updatePossibleMoves([]);
    }
  }, [gameRef, onMoveAttempt, selectedSquare, updatePossibleMoves]);
  const handleMouseOverSquare = useCallback((square) => {
    if (selectedSquare || isAnimatingRef.current) return;

    const moves = gameRef.current.moves({ square, verbose: true });
    updatePossibleMoves(moves.map((move) => ({
      to: move.to,
      isCapture: move.flags.includes("c") || move.flags.includes("e"),
    })));
  }, [gameRef, selectedSquare, updatePossibleMoves]);
  const handleMouseOutSquare = useCallback(() => {
    if (!selectedSquare) updatePossibleMoves([]);
  }, [selectedSquare, updatePossibleMoves]);

  const getSquarePos = useCallback(
    (square) => {
      if (!square) return null;

      const file = square.charCodeAt(0) - 97;
      const rank = Number(square[1]) - 1;
      const visualFile = orientation === "white" ? file : 7 - file;
      const visualRank = orientation === "white" ? 7 - rank : rank;

      return {
        left: `${visualFile * 12.5}%`,
        top: `${visualRank * 12.5}%`,
      };
    },
    [orientation],
  );

  const selectedPos = getSquarePos(selectedSquare);
  const capturedPieceOverlayPos = !prefersReducedMotion &&
    isCaptureToFade &&
    boardPosition.manualDrop &&
    finishedCaptureId !== boardPosition.captureAnimationId
    ? getSquarePos(boardPosition.captureSquare)
    : null;
  const capturedPiece = previousPosition[boardPosition.captureSquare];
  const moveStyle = visibleLabel ? getClassificationStyle(visibleLabel) : null;
  const targetSquare = boardPosition.lastMoveSquares.length === 2
    ? boardPosition.lastMoveSquares[1]
    : null;
  const iconPos = getSquarePos(targetSquare);

  return (
    <div
      ref={containerRef}
      className="chessboard-premium w-full h-full flex items-center justify-center bg-[#302e2b] relative"
    >
      <div className="rounded overflow-hidden w-full flex justify-center">
        <MemoizedReactChessboard
          position={boardPosition.fen}
          boardWidth={boardWidth}
          animationDuration={boardPosition.animationDuration}
          arePiecesDraggable
          areArrowsAllowed={false}
          boardOrientation={orientation}
          customPieces={customPieces}
          customDarkSquareStyle={darkSquareStyle || DEFAULT_DARK_SQUARE_STYLE}
          customLightSquareStyle={lightSquareStyle || DEFAULT_LIGHT_SQUARE_STYLE}
          customArrows={arrows}
          onPieceDrop={handlePieceDrop}
          onMouseOverSquare={handleMouseOverSquare}
          onMouseOutSquare={handleMouseOutSquare}
          onSquareClick={handleSquareClick}
          onPromotionCheck={isPromotionAnimation}
        />
      </div>

      {capturedPieceOverlayPos && capturedPiece && CUSTOM_PIECES[
        `${capturedPiece === capturedPiece.toUpperCase() ? "w" : "b"}${capturedPiece.toUpperCase()}`
      ] && (
        <div
          key={`manual-capture-${boardPosition.captureAnimationId}`}
          className="chess-piece-capture absolute z-10 pointer-events-none"
          style={{
            left: capturedPieceOverlayPos.left,
            top: capturedPieceOverlayPos.top,
            width: "12.5%",
            height: "12.5%",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
          onAnimationEnd={() => setFinishedCaptureId(boardPosition.captureAnimationId)}
        >
          {CUSTOM_PIECES[
            `${capturedPiece === capturedPiece.toUpperCase() ? "w" : "b"}${capturedPiece.toUpperCase()}`
          ]({ squareWidth: boardWidth / 8 })}
        </div>
      )}

      {selectedPos && (
        <div
          className="absolute z-10 pointer-events-none bg-[rgba(255,255,50,0.5)]"
          style={{
            left: selectedPos.left,
            top: selectedPos.top,
            width: "12.5%",
            height: "12.5%",
          }}
        />
      )}

      {moveStyle?.img && iconPos && (
        <div
          className="absolute z-20 w-[4.5%] h-[4.5%] transform translate-x-[40%] text-white font-black text-xs sm:text-sm md:text-base lg:text-lg"
          style={{
            left: iconPos.left,
            top: iconPos.top,
            marginTop: "-1%",
            marginLeft: "8%",
          }}
        >
          <img
            src={moveStyle.img}
            alt={moveStyle.label}
            className="w-full h-full object-contain drop-shadow-lg"
          />
        </div>
      )}

      {possibleMoves.map((move) => {
        const pos = getSquarePos(move.to);
        if (!pos) return null;

        return (
          <div
            key={move.to}
            className="absolute z-10 pointer-events-none"
            style={{
              left: pos.left,
              top: pos.top,
              width: "12.5%",
              height: "12.5%",
              display: "flex",
              justifyContent: "center",
              alignItems: "center",
            }}
          >
            {move.isCapture ? (
              <div className="w-full h-full rounded-full border-[6px] border-black/10" />
            ) : (
              <div className="w-[30%] h-[30%] bg-black/20 rounded-full" />
            )}
          </div>
        );
      })}
    </div>
  );
}

export default memo(ChessBoard);
