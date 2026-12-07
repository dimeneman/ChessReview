const EXPECTED_POINTS_GRADIENT = 0.0035;

function expectedPointsFromPawns(evaluation) {
  const cp = Math.max(-10000, Math.min(10000, (evaluation || 0) * 100));
  return 1 / (1 + Math.exp(-EXPECTED_POINTS_GRADIENT * cp));
}

/** Evaluation API values are White-relative pawns; return loss for the mover. */
export function expectedPointsLoss(evalBefore, evalAfter, moverColor) {
  const moverSign = moverColor === "w" ? 1 : -1;
  const beforeForMover = (evalBefore || 0) * moverSign;
  const afterForMover = (evalAfter || 0) * moverSign;
  return Math.max(
    0,
    expectedPointsFromPawns(beforeForMover) - expectedPointsFromPawns(afterForMover),
  );
}

export function cpLossForMover(evalBefore, evalAfter, moverColor) {
  const moverSign = moverColor === "w" ? 1 : -1;
  const loss = ((evalBefore || 0) - (evalAfter || 0)) * moverSign * 100;
  return Math.max(0, Math.min(1000, Math.round(loss)));
}

export function classifyExpectedPointsLoss(loss) {
  if (loss < 0.01) return "Best";
  if (loss < 0.045) return "Excellent";
  if (loss < 0.08) return "Good";
  if (loss < 0.12) return "Inaccuracy";
  if (loss < 0.22) return "Mistake";
  return "Blunder";
}
