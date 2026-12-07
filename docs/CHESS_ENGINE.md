# Chess Engine & Move Classification Engine

This document describes the algorithms, mathematical models, and evaluation heuristics implemented in **ChessReview**.

---

## 1. Centipawn Loss Calculation

Chess engines evaluate board positions in **centipawns (cp)**, where $100\text{ cp} = 1\text{ pawn}$. 

For each ply (half-move):
1. The engine evaluates the position **before** the move is played from White's perspective: $S_{\text{before}}$.
2. The player makes a move $m$, and the engine evaluates the resulting position: $S_{\text{after}}$.
3. The raw centipawn delta is adjusted according to the side to move:

$$\Delta_{\text{raw}} = S_{\text{before}} - S_{\text{after}}$$

$$\text{cp\_loss} = \begin{cases} 
\max(0, \Delta_{\text{raw}}) & \text{if White to move} \\
\max(0, -\Delta_{\text{raw}}) & \text{if Black to move}
\end{cases}$$

To prevent extreme spikes from forced checkmate sequences, `cp_loss` is clamped to a configurable maximum (default $1000\text{ cp}$):

$$\text{cp\_loss}_{\text{capped}} = \min(\text{cp\_loss}, \text{CP\_LOSS\_CAP})$$

---

## 2. Accuracy Calculation

Player accuracy for each individual move is calculated using a linear centipawn decay model:

$$\text{Accuracy}_{\text{move}} = \max\left(0.0, \, \min\left(100.0, \, 100.0 - \frac{\text{cp\_loss}}{5}\right)\right)$$

* **0 Centipawns lost:** $100.0\%$ accuracy
* **50 Centipawns lost:** $90.0\%$ accuracy
* **100 Centipawns lost:** $80.0\%$ accuracy
* **500+ Centipawns lost:** $0.0\%$ accuracy

### Overall Game Accuracy
$$\text{Accuracy}_{\text{side}} = \frac{1}{N} \sum_{i=1}^{N} \text{Accuracy}_i$$
*(Book/Theory moves are excluded from accuracy averages so players are judged strictly on non-book decisions).*

---

## 3. Move Classification Matrix

Centipawn loss is retained for the existing API and accuracy calculation. The classifier grades ordinary moves by **Expected Points (EP) loss** from the mover's point of view:

$$EP(cp) = \frac{1}{1 + e^{-0.0035cp}}, \qquad EP_{loss} = \max(0, EP_{before} - EP_{after})$$

Mate scores are treated as a certain win/loss for EP; mate-to-mate moves additionally compare mate distance so delaying a forced mate is not reported as Best. The ordinary EP bands are exclusive upper bounds:

| Classification | EP loss / condition |
| :--- | :--- |
| **Best** | Engine top move, or less than 0.01 EP loss |
| **Excellent** | 0.01 to less than 0.045 EP loss |
| **Good** | 0.045 to less than 0.08 EP loss (WintrChess calls this “Okay”) |
| **Inaccuracy** | 0.08 to less than 0.12 EP loss |
| **Mistake** | 0.12 to less than 0.22 EP loss |
| **Blunder** | 0.22 EP loss or more |
| **Forced** | Only one legal move was available before the move |
| **Theory** | Resulting board placement matches a position in `openings.json` |
| **Great** | Best move in a critical position: the second line loses at least 0.10 EP, the resulting position is not losing, and the move is not a free-material capture or a forced response |
| **Brilliant** | Best move in a sound, voluntary piece offer: a new non-pawn piece is legally capturable for a net loss of at least two pawns, the mover is not left losing, and the move is not a promotion or forced response |
| **Miss** | Opponent's previous move lost at least 0.10 EP, and this move gives back 70% to less than 140% of that opportunity |
| **Missed Win** | Compatibility label when the mover-relative score drops from above +5.00 to below +2.00 pawns |
| **Missed Mate** | Mover had a forced mate and the played move loses that forced win |

Forced and Theory take precedence. Checkmate is Best. Miss and Missed Win are evaluated before the ordinary EP bands. Brilliant and Great can replace Best only when the move is the engine's top choice and passes their tactical gates. The optional `brilliant_cp_gap` argument remains accepted for compatibility, but a MultiPV centipawn gap alone no longer creates a Brilliant label.

The Brilliant detector checks legal captures and immediate recaptures, including the en-passant capture square. It is intentionally a bounded tactical heuristic rather than a full static-exchange search. See [the classification review](MOVE_CLASSIFICATION_REVIEW.md) for the WintrChess comparison, test examples, and limitations.

---

## 4. Evaluation Bar Normalization

To render an evaluation bar spanning $[-1.0, +1.0]$:
1. Forced mate scores: $+1.0$ for White mate, $-1.0$ for Black mate.
2. Centipawn scores: Clamped to $[-1000, +1000]$ and divided by $1000$:

$$\text{Eval}_{\text{bar}} = \frac{\max(-1000, \, \min(1000, \, \text{cp}))}{1000.0}$$

