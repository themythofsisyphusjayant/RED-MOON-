#!/usr/bin/env python3
"""Distributed training demo (Top-500 #438): two worker processes.

Synchronous data-parallel training of a 2-parameter linear model
(y ~= w*x + b, true w=3, b=1) across two real worker processes
connected by TCP sockets on localhost. Each round the coordinator
broadcasts the parameters, each worker computes the MSE gradient
on its own shard and sends it back, the coordinator averages the
gradients (the all-reduce mean, same rule as
forge_lang/stdlib/disttrain.fg dt_average_gradients) and applies
one SGD step. Loss must fall and parameters must approach (3, 1).

Usage: python3 tools/dist_train_demo.py [--rounds N]
"""
import json
import socket
import subprocess
import sys

SHARDS = [
    ([0.0, 1.0, 2.0, 3.0], [1.0, 4.0, 7.0, 10.0]),
    ([4.0, 5.0, 6.0, 7.0], [13.0, 16.0, 19.0, 22.0]),
]
LR = 0.05


def gradient(params, xs, ys):
    g0 = g1 = 0.0
    for x, y in zip(xs, ys, strict=True):
        err = params[0] * x + params[1] - y
        g0 += 2.0 * err * x / len(xs)
        g1 += 2.0 * err / len(xs)
    return [g0, g1]


def loss(params):
    xs = SHARDS[0][0] + SHARDS[1][0]
    ys = SHARDS[0][1] + SHARDS[1][1]
    return sum((params[0] * x + params[1] - y) ** 2
               for x, y in zip(xs, ys, strict=True)) / len(xs)


def worker(shard_idx, port):
    xs, ys = SHARDS[shard_idx]
    with socket.create_connection(("127.0.0.1", port)) as sock:
        buf = sock.makefile("rwb")
        while True:
            line = buf.readline()
            if not line:
                return 0
            msg = json.loads(line)
            if msg.get("done"):
                return 0
            grad = gradient(msg["params"], xs, ys)
            buf.write((json.dumps({"grad": grad}) + "\n").encode())
            buf.flush()


def coordinator(rounds):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    port = listener.getsockname()[1]
    procs = [subprocess.Popen(
        [sys.executable, __file__, "--worker", str(i), str(port)])
        for i in range(2)]
    conns = []
    for _ in range(2):
        conn, _ = listener.accept()
        conns.append(conn.makefile("rwb"))
    listener.close()
    params = [0.0, 0.0]
    first_loss = loss(params)
    for _ in range(rounds):
        grads = []
        for buf in conns:
            buf.write((json.dumps({"params": params}) + "\n").encode())
            buf.flush()
        for buf in conns:
            grads.append(json.loads(buf.readline())["grad"])
        avg = [sum(g[j] for g in grads) / len(grads) for j in range(2)]
        params = [params[j] - LR * avg[j] for j in range(2)]
    for buf in conns:
        buf.write(b'{"done": true}\n')
        buf.flush()
        buf.close()
    for proc in procs:
        proc.wait(timeout=30)
    final_loss = loss(params)
    print(f"workers=2 rounds={rounds} "
          f"loss {first_loss:.4f} -> {final_loss:.6f} "
          f"params w={params[0]:.4f} b={params[1]:.4f}")
    ok = final_loss < first_loss * 0.01 and abs(params[0] - 3.0) < 0.1
    print("ALL PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        sys.exit(worker(int(sys.argv[2]), int(sys.argv[3])))
    rounds = 200
    if "--rounds" in sys.argv:
        rounds = int(sys.argv[sys.argv.index("--rounds") + 1])
    sys.exit(coordinator(rounds))
