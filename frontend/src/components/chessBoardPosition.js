export const fenToPieceMap = (fen) => {
  const placement = fen?.split(" ")[0];
  if (!placement) return {};

  const pieces = {};
  placement.split("/").forEach((row, rowIndex) => {
    let file = 0;
    for (const character of row) {
      if (/\d/.test(character)) {
        file += Number(character);
      } else {
        pieces[`${String.fromCharCode(97 + file)}${8 - rowIndex}`] = character;
        file += 1;
      }
    }
  });
  return pieces;
};

export const fenPieceToPieceCode = (piece) => {
  if (!piece) return null;
  return `${piece === piece.toUpperCase() ? "w" : "b"}${piece.toUpperCase()}`;
};

export const isCapturedPieceRender = ({
  isCaptureToFade,
  manualDrop,
  square,
  captureSquare,
  pieceCode,
  capturedPieceCode,
}) => Boolean(
  isCaptureToFade &&
    !manualDrop &&
    square === captureSquare &&
    pieceCode === capturedPieceCode,
);

/** Compare settled board piece nodes against the placement field of a FEN. */
export const compareFenAndRenderedPieces = (fen, renderedPieces) => {
  const expected = fenToPieceMap(fen);
  const bySquare = new Map();

  for (const renderedPiece of renderedPieces) {
    const pieces = bySquare.get(renderedPiece.square) ?? [];
    pieces.push(renderedPiece);
    bySquare.set(renderedPiece.square, pieces);
  }

  const missing = [];
  const extra = [];
  const mismatched = [];
  const duplicates = [];
  const invisible = [];

  for (const [square, expectedPiece] of Object.entries(expected)) {
    const renderedAtSquare = bySquare.get(square) ?? [];
    if (renderedAtSquare.length === 0) {
      missing.push({ square, piece: fenPieceToPieceCode(expectedPiece) });
      continue;
    }

    if (renderedAtSquare.length > 1) {
      duplicates.push({ square, pieces: renderedAtSquare.map(({ piece }) => piece) });
    }

    const expectedCode = fenPieceToPieceCode(expectedPiece);
    for (const renderedPiece of renderedAtSquare) {
      if (renderedPiece.piece !== expectedCode) {
        mismatched.push({ square, expected: expectedCode, actual: renderedPiece.piece });
      }
      if (!renderedPiece.visible) {
        invisible.push({ square, piece: renderedPiece.piece });
      }
    }
  }

  for (const [square, renderedAtSquare] of bySquare) {
    if (!Object.hasOwn(expected, square)) {
      extra.push({ square, pieces: renderedAtSquare.map(({ piece }) => piece) });
    }
  }

  return {
    matches:
      missing.length === 0 &&
      extra.length === 0 &&
      mismatched.length === 0 &&
      duplicates.length === 0 &&
      invisible.length === 0,
    expectedCount: Object.keys(expected).length,
    renderedCount: renderedPieces.length,
    missing,
    extra,
    mismatched,
    duplicates,
    invisible,
  };
};
