import assert from "node:assert/strict";

import { Chess } from "chess.js";

import {
  compareFenAndRenderedPieces,
  fenPieceToPieceCode,
  fenToPieceMap,
  isCapturedPieceRender,
} from "../src/components/chessBoardPosition.js";

const renderedPiecesFromChessBoard = (game) => game.board().flatMap((rank, rankIndex) =>
  rank.flatMap((piece, fileIndex) => piece
    ? [{
      square: `${String.fromCharCode(97 + fileIndex)}${8 - rankIndex}`,
      piece: `${piece.color}${piece.type.toUpperCase()}`,
      visible: true,
    }]
    : []),
);

const expectPositionToMatch = (game, label) => {
  const renderedPieces = renderedPiecesFromChessBoard(game);
  const fenPieces = fenToPieceMap(game.fen());
  const renderedMap = Object.fromEntries(
    renderedPieces.map(({ square, piece }) => [
      square,
      piece[0] === "w" ? piece[1] : piece[1].toLowerCase(),
    ]),
  );

  assert.deepEqual(renderedMap, fenPieces, `${label}: FEN conversion differs from chess.js board`);
  assert.deepEqual(
    compareFenAndRenderedPieces(game.fen(), renderedPieces),
    {
      matches: true,
      expectedCount: renderedPieces.length,
      renderedCount: renderedPieces.length,
      missing: [],
      extra: [],
      mismatched: [],
      duplicates: [],
      invisible: [],
    },
    `${label}: each FEN piece must have exactly one visible rendered component`,
  );
};

const runTest = (name, callback) => {
  callback();
  console.log(`PASS ${name}`);
};

runTest("every FEN piece maps to one rendered piece after each move", () => {
  const scenarios = [
    {
      name: "capture",
      fen: "4k3/8/8/3r4/4P3/8/8/4K3 w - - 0 1",
      moves: ["exd5"],
    },
    {
      name: "castling",
      fen: "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
      moves: ["O-O", "O-O-O"],
    },
    {
      name: "en passant",
      fen: "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
      moves: [{ from: "e5", to: "d6" }],
    },
    {
      name: "promotion",
      fen: "4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
      moves: [{ from: "a7", to: "a8", promotion: "q" }],
    },
  ];

  for (const scenario of scenarios) {
    const game = new Chess(scenario.fen);
    expectPositionToMatch(game, `${scenario.name}, initial position`);

    for (const move of scenario.moves) {
      game.move(move);
      expectPositionToMatch(game, `${scenario.name}, ${game.history().at(-1)}`);
    }
  }
});

runTest("capture fade applies to the captured piece, never the capturer", () => {
  const game = new Chess("4k3/8/8/3r4/4P3/8/8/4K3 w - - 0 1");
  const previousPosition = fenToPieceMap(game.fen());
  const move = game.move("exd5");
  const captureSquare = move.to;
  const capturedPieceCode = fenPieceToPieceCode(previousPosition[captureSquare]);
  const captureProps = {
    isCaptureToFade: true,
    manualDrop: false,
    square: captureSquare,
    captureSquare,
    capturedPieceCode,
  };

  assert.equal(isCapturedPieceRender({ ...captureProps, pieceCode: "bR" }), true);
  assert.equal(isCapturedPieceRender({ ...captureProps, pieceCode: "wP" }), false);
  expectPositionToMatch(game, "after capture animation settles");
});

runTest("FEN comparison reports missing, duplicate, mismatched, and invisible pieces", () => {
  const fen = "4k3/8/8/3r4/4P3/8/8/4K3 w - - 0 1";
  const renderedPieces = [
    { square: "e8", piece: "bK", visible: true },
    { square: "d5", piece: "bR", visible: false },
    { square: "d5", piece: "bR", visible: true },
    { square: "e4", piece: "bP", visible: true },
    { square: "a1", piece: "wQ", visible: true },
  ];

  const comparison = compareFenAndRenderedPieces(fen, renderedPieces);

  assert.equal(comparison.matches, false);
  assert.deepEqual(comparison.missing, [{ square: "e1", piece: "wK" }]);
  assert.deepEqual(comparison.extra, [{ square: "a1", pieces: ["wQ"] }]);
  assert.deepEqual(comparison.mismatched, [{ square: "e4", expected: "wP", actual: "bP" }]);
  assert.deepEqual(comparison.duplicates, [{ square: "d5", pieces: ["bR", "bR"] }]);
  assert.deepEqual(comparison.invisible, [{ square: "d5", piece: "bR" }]);
});
