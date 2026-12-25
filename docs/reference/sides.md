# The sides of the players

What the original does with `autoteambalance`: when it refuses a side, what the automatic choice gives, and whom it moves. Here: `session/sides.py`. Read in `HD2DS.exe` and recorded on it on
2026-12-25 with up to six scripted players (Arctic3 and Africa1 with objectives, Arctic1 in deathmatch).

## The shares

`<BALANCED allied axis>` of the map list: 60 and 40 on Africa1, Africa4 and Czech2 with objectives, 50 and 50 on the other maps with sides, nothing in deathmatch and cooperative. The clients are
told the right numbers (`message-fields.md`, *map*). In its own rules the original **mixes the two up** [CONFIRMED: experiment, and read from the running server]: the *Axis* get the
share of `allied`. In what follows `first` is `allied` and `second` is `axis`; both are -1 without the element.

## Which side a player gets

* **A wanted side** is refused if afterwards |Axis - first / second * Allies| > 1.5 (0x78A6F0) [CONFIRMED: experiment, ten choices on Africa1]. With equal shares 1:0 and 2:1 are allowed, 2:0 and
  3:1 are not. Which side is too large does not matter: at 4 to 0 the smaller one is refused too. The program does not look at the style [static].
* **The automatic choice** gives the Allies if they are not more than the Axis, otherwise the Axis. The player still counts on the side before, and the shares do not matter
  [CONFIRMED: experiment, five choices].
* With `autoteambalance 0` nothing is refused.

## When the map begins, or begins again

0.1 s after a restart and after a change of the map, before the list of all sides (type 12), 0x78A850 evens them out if the rule is on:

1. The Axis should have `players * (first * 0.01)`, cut to a whole number. The program calculates in single precision, so 60 % of 5 are 2 and not 3.
2. If the Axis have more than one player more or less, the last slots of the larger side change until the number is right. A difference of one stays.

| Players by slot (0 Axis, 1 Allies) | 50/50 and 60/40 | | Players by slot | 50/50 and 60/40 |
|---|---|---|---|---|
| 0000 | 0011 | | 10111 | the same |
| 1111 | 1100 | | 000000 | 000111 |
| 0100 | the same | | 111111 | 111000 |
| 1011 | the same | | 000100 | 000111 |
| 00000 | 00111 | | 101000 | the same |
| 11111 | 11100 | | 111011 | 111000 |
| 01000 | 01011 | | | |

* Who has not chosen a side, or is still loading the map, counts among the players, is in the list with 2 and stays without a side: with one such player 00000 became 00011 on Africa1. Here that is so
  from the DirectPlay connection on; from when on the original counts somebody is [UNKNOWN].
* Without shares the Axis should have nobody: in a deathmatch with `autoteambalance 1` everybody became Allied, only a single Axis player stayed.
* No message 14 tells of the change, only the list. A moved player who asks for a life with the equipment of the old side gets it on the old side, also the next time; with equipment of the new side it is
  the new one [CONFIRMED: experiment].

## What a moved real client does

Seen with HD2.exe on 2026-12-25 on Africa1, three times on this server and twice on the original, the points below were the same on both. Not the same: the view behind the countdown after a move, and the ping in
the list of players, 0 here and 4 to 5 there [cause UNKNOWN].

* The equipment screen opens by itself with the new side, its weapons and no equipment. Who chooses one starts on the new side when the round begins.
* Who leaves the screen without choosing gets a green screen without boxes when the round begins, and leads out of it with Esc and the player's settings. With equipment chosen in the
  round that runs, the client does not start until the map begins again.
* After a move the client's countdown of the warm-up is too short, by about as long as the equipment screen was open [HYPOTHESIS]. The round begins on time.
