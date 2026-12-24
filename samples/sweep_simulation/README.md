# Busy against all, simulated

Whether `--sweep busy` finds you better than sweeping every channel, on a street invented by
`simulate_sweep.py` and with Enodia's own code doing everything else. It is a measurement of a
model, not of a walk.

A log cannot answer it. A walk that sweeps every channel looks at each one every five seconds
or so, and `busy` is for looking at the channels with networks close by more often than that:
a log replayed with some of its channels taken out can only say what a slower radio would have
heard, never what a faster one would. So the radio is simulated. Each round a strategy asks for
is heard channel by channel, a tenth of a second each, from where the walker is while that
channel is being swept, and the clock that moves on is the one `ChannelPlanner` plans by.
What decides is not simulated: the map is built by `add_to_map` from a log and a notebook, as
`--map-add --pace movement` builds one, and each run is the loop of `--locate --watch`, planned by
`ChannelPlanner.sweep`, filled in by `LastHeard`, located by `follow`, kept to a walk by `Pace` and
shown while `OnTheMap` says it is on the map.

The street is six blocks of 110 m, once with 18 routers a block and once with 6, over 38
channels, and its model is stated at the top of the script so that it can be argued with. Each
of ten streets is mapped from two walks of full sweeps, one each way on two days, and located on
a third day by a walk that goes four and a half blocks, stops for half a minute, turns round at a
corner and comes back two. Every strategy hears the same street on the same day.

- `simulate_sweep.py`: the simulation, deterministic, about a minute and a half on eight cores
- `sweep-check.txt`: what it reports

  ```bash
  uv run python samples/sweep_simulation/simulate_sweep.py > samples/sweep_simulation/sweep-check.txt
  ```

`tests/test_samples.py` holds the report to what the script writes, with `ENODIA_SLOW=1`.

`--pace movement` was the default when this was measured, and is legacy now. With the map made by the
clock instead, every row of both streets comes out 0.8 to 1.6 m closer and in the same order, and
`busy` is still closer than sweeping everything on every one of the ten streets.

It has been measured again since the pace changed after Enodia 0.12.0, when `Pace` was given 1 m/s²
to speed up and slow down with instead of 0.1. At 0.1 every row of the thin street was 0.4 to 0.9 m
closer than it is now, and the crowded one's were within 0.1 m. On three real outings it was the new
pace that came closer, by 1.2 to 3.2 m, and that is what decided it:
[a walk has a pace](../../docs/design.md#a-walk-has-a-pace).

## What it says

On both streets `busy` at an interval of two seconds came out closest, and closer than sweeping
everything on every one of the ten streets: what the run showed was 8.3 m from the walker on average
on the crowded street, where it was 10.5 m, and 13.1 m on the thin one, where it was 15.7 m. After a
corner it showed the new block sooner on nine streets of ten, at 2.3 and 2.8 seconds on average
instead of 4.4 and 5.8.

About half of that is answering more often. An answer from a sweep of everything stands for five
seconds, and the walker goes on seven metres in them. The rest is a better answer: the column *when
given* measures each answer at the moment it is given, and there it is 9.1 m against 7.9 m on the
crowded street and 14.6 m against 12.8 m on the thin one. A sweep of every channel hears its
networks over 4.4 seconds of walking and a round of twelve channels over 1.5.

Shorter is not better past that. At one second a round sweeps five channels, the fifth of a
second of asking and waiting is a quarter of the round, and each answer is a little worse than
at two seconds, 8.2 m against 7.9 m when given. Sweeping everything back to back, `--sweep all`
at an interval of one second, gains nothing on an interval of five: a round still takes 4.4
seconds.

The last row, `busy` and nothing else, is `--sweep busy` with no interval asked for, where the
planner chooses it. It asks for a third of the channels a round, thirteen here where two seconds
have room for twelve, and comes round as often as this card takes them with a fifth of the time
to spare, every 2.04 seconds. So it did about what `busy` does at two seconds: 8.3 m and 13.5 m from
the walker, 2.2 m closer than sweeping everything on both and closer on every one of the ten
streets, with the new block shown 2.2 and 3.2 seconds after a corner. The interval is
this card's, and that is the reason the round is what the planner chooses: on a card that takes
half as long over a channel the same thirteen come round every second, and the two seconds asked
for here would be two thirds of its channels. It is also all that this says for a third: one
card, and about the round that did best on it.

None of it says the gain survives a real street, a real card and a real daemon, whose costs of
asking are not this model's. The street here is kinder than a real one: each pass of the Dolores
outing, held out and located from the rest of its map, comes out 38 m from where it was taken on
average, two and a half to four times what the streets here do. What it does say is that `busy` is
worth walking with, left to choose or at the `-t 2` that is this card's best, before anything is
built on top of it.
