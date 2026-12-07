# Alerts log

The durable record of margin-of-safety trips, so a trip is not lost when nobody reads a run's output.
Written only by `longview watch` (or `longview tracker watch --append-alerts`), which appends one dated line per tripped tier.
Never edit or delete a line: `longview validate` fails if anything but appended lines changed.

