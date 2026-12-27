# tests

The real configuration between two stand-ins that only say their own name. No Core, no Broker, no database, no internet.

| File | What it does |
|---|---|
| [`cases.json`](cases.json) | every request, and who must answer it with what |
| [`upstreams.caddy`](upstreams.caddy) | the stand-ins: each answers its name, the path it got, the client address it was told |
| [`send.py`](send.py) | writes each request to the socket as it stands, and judges the answer |
| [`logs.py`](logs.py) | sends invented keys in every place one may stand, with the Core there and with the Core gone, and reads both logs |
| [`run.sh`](run.sh) | checks and runs the sixteen forms the four switches give, then the logs |

For example, one line of `cases.json`:

```
{"name": "refused: /%6fps/counters", "method": "GET", "target": "/%6fps/counters", "status": 404, "by": "edge"}
```

`%6f` is an `o`. The path is the operator's, only written so that a careless rule would miss it.

## Run and check it alone

```
./run.sh            everything
./run.sh --check    only the configuration; nothing is started
```
