# Move classification review and implementation

## WintrChess study

The current WintrChess game-review path in `shared/src/lib/reporter` classifies in this order: Forced, Theory, checkmate, top engine move, then expected-points loss. It can promote a top move to Critical (mapped here to Great) or Brilliant after a separate tactical check. The curve is `EP = 1 / (1 + exp(-0.0035 × cp))`; the ordinary loss bands are Best `<0.01`, Excellent `<0.045`, Okay `<0.08`, Inaccuracy `<0.12`, Mistake `<0.22`, then Blunder. ChessReview retains its existing Good label for WintrChess's Okay band.

WintrChess's separate `wintrchess-lib` classifier adds Miss using the preceding move's win-percent loss: the prior move must lose at least its Inaccuracy threshold, and the current move must give back 70% to less than 140% of that amount. The repository describes this package as not yet used by the live deployment. ChessReview adapts this stateful idea while keeping its current review response schema.

Brilliant is not inferred from a large score gap. WintrChess first requires a voluntary, sound, important best move, then looks for genuinely unsafe material and checks whether the offer is poisoned or already trapped. Great (Critical in its live reporter) requires a best move whose second line gives up meaningful expected points; free material captures and moves that are forced or still leave an easy win do not qualify.

Primary sources:

- [WintrChess live classifier order](https://raw.githubusercontent.com/WintrCat/wintrchess/master/shared/src/lib/reporter/classify.ts)
- [WintrChess expected-points loss bands](https://raw.githubusercontent.com/WintrCat/wintrchess/master/shared/src/lib/reporter/classification/pointLoss.ts)
- [WintrChess expected-points curve](https://raw.githubusercontent.com/WintrCat/wintrchess/master/shared/src/lib/reporter/expectedPoints.ts)
- [WintrChess Brilliant checks](https://raw.githubusercontent.com/WintrCat/wintrchess/master/shared/src/lib/reporter/classification/brilliant.ts)
- [WintrChess critical-move checks](https://raw.githubusercontent.com/WintrCat/wintrchess/master/shared/src/lib/reporter/classification/critical.ts)
- [WintrChess library Miss rule](https://raw.githubusercontent.com/WintrCat/wintrchess-lib/master/src/classify/lib/classifications/miss-move.ts)

## ChessReview before these changes

The backend already compared each played move with Stockfish's MultiPV top move and had special labels for Brilliant, Great, Missed Win, Missed Mate, and Theory. Its ordinary categories used fixed centipawn-loss cutoffs. Its Brilliant shortcuts treated a large MultiPV CP gap as proof of brilliance and compared White-relative material totals, so Black sacrifices were not handled symmetrically and a piece offer that did not immediately change material was missed. Great was assigned to any top move in a position with an absolute evaluation above two pawns, including lost positions. Forced moves and opponent-error Misses were absent from the backend.

The before/after CP delta was made absolute before classification. That made an improving move look like it had lost material or evaluation. Missed Mate triggered whenever the pre-move score was mate, including a forced mate against the player. Missed Win used White-relative thresholds without converting them for Black. Batch and streaming review duplicated the move loop, so fixes could drift. The frontend's deviation classifier was a separate raw-CP implementation with no expected-points bands.

## Comparison findings

### Missing cases

- The backend did not classify a sole legal move as Forced.
- There was no stateful Miss label tied to the opponent's preceding mistake.
- Brilliant detection did not find a normal offer that leaves a piece hanging, and the material-sign test was asymmetric for Black.
- Great had no second-line comparison and did not distinguish a critical move from an easy move in a winning position.
- Mate distance was collapsed into a huge CP proxy, so preserving a forced mate at a longer distance could look lossless.
- Manual deviations used raw CP cutoffs, so the same evaluation swing could receive a different label than a PGN move.

### Incorrect cases and possible bugs

- `abs(cp_loss)` turned evaluation improvements into positive losses.
- The old Missed Win test compared White-relative numbers directly for both players, so its result was wrong for Black.
- Any pre-move mate score could produce Missed Mate, including a forced mate against the player that the move successfully delayed or escaped.
- A raw 300 cp MultiPV gap could produce Brilliant without a sacrifice; `material_after < material_before` could not detect most sacrifices and used a White-relative material total.
- Great used `abs(score_before) > 200`, so a move could be called Great in a losing position without evidence that it was uniquely important.
- Batch and streaming loops duplicated all of these decisions, creating a path for result mismatches.

### Edge cases now handled

- White and Black use the same mover-relative score conversion; improvements produce zero CP loss.
- A player escaping a mate is not reported as having missed mate. A winning mate that becomes unavailable is.
- Mate-in-N progress is compared by distance. A defender is penalized when the opponent's mate gets closer, while extending an unavoidable mate is not treated as a loss.
- Castling is compared as the same `chess.Move` as the engine line; promotions are never Brilliant, and queen promotions are not Great.
- En passant uses the captured pawn's square for free-capture and sacrifice checks, rather than the empty destination square.
- A move that checkmates is Best; a sole legal move is Forced before book lookup.
- A free capture does not receive Great, while immediate recaptures and mate-in-one counterplay are considered before accepting a sacrifice as Brilliant.

### Classification accuracy improvements

- Expected-points loss makes the threshold position-sensitive: an equal-position pawn drop matters differently from the same CP loss in a clearly won game.
- The previous-opponent-error comparison identifies a missed opportunity without turning every weak move into Miss.
- Critical-move and sacrifice labels now require evidence from MultiPV alternatives, resulting evaluation, legal captures, and immediate exchanges.
- The previous absolute CP delta was replaced with a non-negative mover-relative loss, so improvements no longer lower a player's accuracy.
- Batch and streamed reviews now pass the same board, book, and previous-move context to the classifier.

## Changes made

1. Backend CP loss is now mover-relative and one-sided: a position improvement has zero loss. The root MultiPV score is reused for the before score, avoiding an extra search and making best-move ranking and loss use the same root snapshot.
2. Normal move labels use the WintrChess expected-points sigmoid and bands. CP loss remains in the existing API response and accuracy calculation.
3. Classification order now handles Forced, Theory, checkmate, lost forced mates, Miss, the existing Missed Win compatibility case, normal quality bands, and finally Great/Brilliant overrides for top moves.
4. Mate-to-mate evaluations compare the mate distance separately. Losing a winning mate becomes Missed Mate; delaying an available win is not flattened to a zero EP loss.
5. Great requires a top move, a meaningful expected-points gap to the second line, a non-losing result, and a non-forced critical position. Captures of free material do not become Great.
6. Brilliant requires a top move and a sound new piece offer. The tactical check examines legal captures, immediate recaptures, and mate-in-one counterplay. It includes the moving side explicitly, handles Black equally, and excludes promotions and forced check evasions.
7. Batch and streaming review use the same classification decisions, including the preceding move's loss for Miss. The JSON response fields are unchanged.
8. Live deviation labels in the frontend use expected-points loss too. Miss and Forced labels render in the existing classification UI; legacy Missed Win entries display and count as Miss.

## Decision flow

```mermaid
flowchart TD
    A[Position before move] --> B{Only one legal move?}
    B -- Yes --> F[Forced]
    B -- No --> C{Resulting position in opening data?}
    C -- Yes --> T[Theory]
    C -- No --> D{Move checkmates?}
    D -- Yes --> Best[Best]
    D -- No --> E{Winning mate lost?}
    E -- Yes --> MM[Missed Mate]
    E -- No --> M{Gives back prior opponent error?}
    M -- Yes --> Miss[Miss]
    M -- No --> W{Drops +5 pawns to below +2?}
    W -- Yes --> MW[Missed Win]
    W -- No --> G{Is engine top move?}
    G -- Yes --> H{Sound voluntary sacrifice?}
    H -- Yes --> Br[Brilliant]
    H -- No --> I{Critical with second-line loss >= 0.10 EP?}
    I -- Yes --> Gr[Great]
    I -- No --> Best
    G -- No --> J[Expected-points loss bands]
    J --> K[Best < .01; Excellent < .045; Good < .08]
    K --> L[Inaccuracy < .12; Mistake < .22; otherwise Blunder]
```

## Label examples

Examples describe the inputs that trigger each label; engine scores are position-dependent, so they are not a promise that a particular SAN move always receives that label.

| Label | Example |
| --- | --- |
| Forced | A king has exactly one legal escape from check. |
| Theory / Book | The resulting opening position is present in `openings.json`. |
| Best | The move matches the top engine line, or loses less than 0.01 EP. |
| Excellent | A non-best move gives up about 0.03 EP. |
| Good | A non-best move gives up about 0.06 EP. |
| Inaccuracy | A non-best move gives up about 0.10 EP. |
| Mistake | A non-best move gives up about 0.16 EP. |
| Blunder | A non-best move gives up at least 0.22 EP. |
| Great | The best move keeps a non-losing position while the second line loses at least 0.10 EP, without simply taking free material. |
| Brilliant | The best move voluntarily leaves a newly vulnerable rook or queen worth at least two pawns, but the engine's resulting evaluation remains sound and accepting the offer does not win material safely. |
| Miss | The opponent just lost 0.15 EP; the reply then loses 0.12 EP, giving back a comparable amount. |
| Missed Win | The mover's evaluation falls from above +5.00 pawns to below +2.00 pawns. |
| Missed Mate | The mover had a forced mate before the move and no longer has a winning mate afterward. |

## Test coverage

`tests/test_review_engine.py` covers all output labels, the expected-points bands, both colors' evaluation perspective, improvement vs loss, checkmate and mate-distance changes, previous-move Miss context, Brilliant and Great gates, free captures, castling, promotion, and en passant's off-destination victim square.

## Remaining limitations

- Engine depth and MultiPV quality still determine the input scores. A shallow or unstable search can change a label near any threshold.
- The Brilliant safety check is a bounded material and immediate-reply heuristic, not a full static-exchange evaluation or a deep refutation search. It may miss long tactical counterplay, x-rays, pins, and trapped-piece subtleties that WintrChess's richer helpers cover.
- Opening matching keeps the project's existing board-placement key. Since it does not encode side to move, castling rights, or en-passant state, a rare same-placement transposition can inherit a Theory label.
- Miss requires the previous ply's evaluation loss. It cannot be inferred for the first move or when either search score is missing.
- Accuracy remains the project's existing linear CP-loss measure. Only move labels use Expected Points, so accuracy percentages and label severity intentionally use different scales.
