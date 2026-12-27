# Demo data

`seed-demo` fills an empty outlet with a Delhi-style North Indian restaurant called Tadka House: 46 dishes, 23 ingredients with recipes, 14 tables, 6 staff, 12 guests, an offer code, two draft journeys, reservations, a week of paid bills and a few live orders.

```
python -m app.cli seed-demo            # owner@tadkahouse.example / Owner@1234
```

In the stack: `docker compose exec api python -m app.cli seed-demo`. It refuses to run on an outlet that already has data. Never run it on a client's live system.

Options: `--owner-password` and `--staff-password` replace the documented passwords (use them on anything public), and `--if-empty` does nothing when an outlet already exists, so it is safe to run on every start.

| Who | Sign in |
|---|---|
| Owner | owner@tadkahouse.example / Owner@1234 |
| Other staff | their email and `Demo@1234`, or their PIN on a registered tablet (1111 to 6666) |

For a walkthrough to show a prospect, see [reference/demo-script.md](../reference/demo-script.md).
