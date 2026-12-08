# Deployment

> **What is actually running.** The app is live at
> **<https://rag-search-kadm.vercel.app>**, with the API on AWS EC2 in Sydney at
> **<https://arun-rag.duckdns.org>** — see
> [The live deployment](#the-live-deployment) for its exact shape, cost and
> verification. The Hugging Face Spaces path below remains the zero-cost
> alternative, and is also live: <https://rag-search-blush.vercel.app> backed by
> the Space <https://rwtarun082-neww.hf.space>. The Lambda template at the end
> serves only the query half.

**The recommended free path is [Hugging Face Spaces + Vercel](#free-deployment-hugging-face-spaces--vercel).**
The AWS Lambda template below predates the workspace programme and serves only
the query half — see [Lambda's limits](#what-lambda-cannot-do) before choosing it.

Three deployment targets are documented here, in the order they are worth
considering: the **EC2 setup that is actually live**, **Hugging Face Spaces** as
the zero-cost alternative, and the **Lambda template**, which predates the
workspace programme and only serves the query half.

All three share one property: the front end and the API are deployed
independently and know about each other through exactly two environment
variables. Getting those wrong is the only way any of them fails, so they are the
first thing to check.

## The two variables

| Variable | Set on | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | frontend, at **build** time | the backend's public URL, no trailing slash |
| `ALLOWED_ORIGINS` | backend | the frontend's public URL, comma-separated for several |

They point at each other. A frontend built against the wrong API URL cannot be
fixed by redeploying the backend — `NEXT_PUBLIC_*` is inlined into the client
bundle at build time, so it needs a rebuild.

`ALLOWED_ORIGINS` is not decoration. The browser calls the API directly, so this
is the only thing between an endpoint that spends Groq budget and any page on
the internet. `*` is accepted and logs a warning; it should not be used on a
deployment that costs money.

## Backend

```bash
sam build --template aws/template.yaml
sam deploy --guided        # first time only, then: sam deploy
```

Set on the function:

```
GROQ_API_KEY=...                                   # generation only
ALLOWED_ORIGINS=https://<your-app>.vercel.app
RATE_LIMIT_PER_SECOND=1                            # optional, defaults shown
RATE_LIMIT_BURST=10
```

**The index ships with the deployment.** `index/` is gitignored and built by
`scripts/build_embeddings.py` then `scripts/build_index.py`. It must exist in
the deployment package or every request answers 503 with "Index not available" —
which `/health/deep` reports as a failing `index` check rather than leaving you
to guess.

The rate limiter and the evaluation cache are both per-process. Lambda gives
each concurrent execution its own process, so the effective rate limit is the
configured rate times the concurrency. If that matters, cap reserved concurrency
or move the limiter to shared state.

## Frontend

```bash
cd frontend
vercel                     # first time: links the project
vercel --prod
```

Set in the Vercel project, for the environments you build:

```
NEXT_PUBLIC_API_URL=https://<api-id>.execute-api.<region>.amazonaws.com/prod
```

`vercel.json` pins the framework, the build and install commands, and three
response headers. It deliberately does not set `NEXT_PUBLIC_API_URL`: committing
a deployment's API URL into the repo makes every environment share one backend.

## Verifying a deployment

In order, because each step's failure looks like the next step's:

```bash
curl -s "$API/health"                     # process is up
curl -s "$API/health/deep"                # index present, key set, disk free
curl -s "$API/config"                     # corpus size — 0 chunks means no index
curl -sD- -o /dev/null -X POST "$API/query" \
  -H 'Content-Type: application/json' \
  -H "Origin: https://<your-app>.vercel.app" \
  -d '{"question":"test"}' | grep -i access-control-allow-origin
```

If the last command prints no `access-control-allow-origin` header, the browser
will block the response even though `curl` sees a 200. That is the single most
common deployment failure, and it looks like a frontend bug from the browser.

## What is not automated

There is no CI deployment step. CI builds the index and runs the tests; shipping
is manual and deliberate, because both deploys carry credentials this repository
does not hold.

---

# The live deployment

**App: <https://rag-search-kadm.vercel.app>**
**API: <https://arun-rag.duckdns.org>**

The free alternative stays up beside it: <https://rag-search-blush.vercel.app>,
backed by the Hugging Face Space <https://rwtarun082-neww.hf.space>. Each Vercel
project is built against its own API, and the EC2 server's `ALLOWED_ORIGINS`
lists both Vercel origins.

| Piece | What it is |
|---|---|
| Front end | **Vercel**, imported from GitHub with root directory `frontend/`, `NEXT_PUBLIC_API_URL=https://arun-rag.duckdns.org`, redeploying on every push to `main` |
| Compute | One **EC2 `t4g.small`** — 2 vCPU Graviton (ARM64), 2 GiB RAM, Ubuntu 24.04, `ap-southeast-2` (Sydney) |
| Region reason | A new account on the AWS Free plan is limited to one region; Mumbai (`ap-south-1`) needs a paid plan, so the instance runs in Sydney |
| Address | Elastic IP, so the DuckDNS record survives a stop and start |
| Sizing reason | The API holds **743 MB resident** with the model and index loaded. `t3.micro`'s 1 GB — the free-tier size — cannot hold it. |
| Runtime | Docker 29 with `docker compose` (API + Caddy), image built **on the instance** so nothing is cross-compiled for ARM — the build takes 20–40 minutes |
| Corpus | Baked into the image at build time, with the ColBERT and embedding weights, so a cold start loads from local disk instead of downloading models and re-indexing |
| TLS | **Caddy** reverse proxy, Let's Encrypt certificate, renewed automatically |
| DNS | DuckDNS subdomain — free, and enough for a certificate |
| Storage | 30 GB EBS gp3 root volume plus 2 GB swap; the index directory is a named volume on it, so **uploads survive a restart** and `STORAGE_EPHEMERAL` is legitimately `0` |
| Queue | In-process worker thread. `/queue` reports `durable: false` rather than implying otherwise. |

## Reproducing it on a fresh instance

`docker-compose.yml` runs the API and Caddy together; `Caddyfile` and
`.env.example` are the only other inputs.

```bash
cp .env.example .env && chmod 600 .env   # GROQ_API_KEY, ALLOWED_ORIGINS, API_DOMAIN
docker compose up -d --build
```

The security group needs inbound 22 (your IP only), 80 and 443. Port 8000 is
bound to localhost and stays closed. Locally, `docker compose up api` skips
Caddy.

## Step by step on a fresh AWS account

1. **Pick the region first.** On the Free plan a new account is locked to one
   region; this deployment uses `ap-southeast-2` (Sydney).
2. **Launch** a `t4g.small` with Ubuntu 24.04 (ARM64), a 30 GB gp3 root volume
   and a key pair. Security group: SSH from your **IPv4** address, HTTP and
   HTTPS from anywhere.
3. **Allocate an Elastic IP** and associate it with the instance.
4. **Point a DuckDNS subdomain** at the Elastic IP.
5. **Prepare the box:** add 2 GB of swap (the image build needs it), install
   Docker and the compose plugin, clone the repository.
6. **Configure:** `cp .env.example .env && chmod 600 .env`, then set
   `GROQ_API_KEY`, `API_DOMAIN` (the DuckDNS name) and `ALLOWED_ORIGINS` (every
   Vercel origin that should call this API, comma-separated).
7. **Build and start:** `docker compose up -d --build`. Expect 20–40 minutes on
   two Graviton cores. Caddy obtains the certificate on first request once
   ports 80 and 443 are reachable.
8. **Front end:** a Vercel project with root directory `frontend/` and
   `NEXT_PUBLIC_API_URL=https://<your-subdomain>.duckdns.org`. Add its origin to
   `ALLOWED_ORIGINS` and run `docker compose up -d` again.
9. **Verify** with the commands under [Verifying it](#verifying-it).

## Troubleshooting

- **SSH times out.** The security group's "My IP" option can pick up your PC's
  IPv6 address, which never matches an IPv4-only instance. Replace the rule with
  your IPv4 address as `x.x.x.x/32`.
- **SSH drops while the build runs.** Home routers close idle connections.
  Connect with `ssh -o ServerAliveInterval=30 ...`, or set
  `ServerAliveInterval 30` in `~/.ssh/config`.
- **Generation fails although the key was "set".** Pasting into a hidden
  `read -s` prompt can silently save an empty value. Check the stored length
  without printing the key:
  `awk -F= '/^GROQ_API_KEY=/{print length($2)}' .env` — a Groq key is 56
  characters and starts with `gsk_`.
- **An `.env` edit has no effect.** `env_file` is read when the container is
  created; run `docker compose up -d` (a plain `restart` keeps the old values).

## Why HTTPS was not optional

The frontend is served over HTTPS, and a page loaded over HTTPS cannot call an
HTTP API — the browser blocks it as mixed content before the request leaves. TLS
on the API is therefore load-bearing, not polish, which is what Caddy is for.

## What it costs

About **$17 a month** in `ap-southeast-2`, on-demand, running continuously.
The lines that cost anything:

| Line | Note |
|---|---|
| `t4g.small` | the bulk of the bill |
| EBS gp3, 30 GB | |
| Public IPv4 / Elastic IP | charged since Feb 2024, even while in use |
| DuckDNS, Vercel Hobby, data transfer under 100 GB | free |

This deployment is paid for by the new account's Free plan credits. A 1-year
Compute Savings Plan roughly halves the instance line. **Do not add a load
balancer or a NAT Gateway** — either one costs more than everything above.

## Verifying it

```bash
API=https://arun-rag.duckdns.org
curl -s "$API/health"        # process up
curl -s "$API/health/deep"   # index present, key set, disk free
curl -s "$API/config"        # 148 indexed_chunks, 8 documents
curl -s "$API/evaluation?top_k=5&retriever=dense"
```

Measured against a live `t4g.small` instance of this setup:

| Metric | Local | Live |
|---|---|---|
| Precision@5 | 0.2000 | **0.2000** |
| Recall@5 | 0.9623 | **0.9623** |
| Hit rate | 0.9623 | **0.9623** |
| MRR | 0.8780 | **0.8780** |
| p50 retrieval latency | 27 ms | 48 ms |
| p95 retrieval latency | 33 ms | 55 ms |

Quality is identical because it is a property of the index and the labels.
Latency is not, because it is a property of two Graviton cores versus a desktop
CPU — which is exactly why this platform reports p50 and p95 rather than one
number, and why a latency figure quoted without its machine means little.

## Operating notes

- `ALLOWED_ORIGINS` must list the frontend's exact origin. Vercel preview
  deployments each get their own hostname and are therefore blocked by design;
  add them explicitly if needed. `*` is accepted and logs a warning — it also
  lets any page on the internet spend the deployment's Groq budget.
- `GROQ_API_KEY` lives in a `chmod 600` `.env` on the instance, read by
  `env_file`, and is never baked into the image. `env_file` is read at container
  start, so rotating the key needs `docker compose up -d`, not just an edit.
- `restart: unless-stopped` is what makes the deployment survive a reboot or an
  AWS maintenance event without a human.
- 2 GB of swap is configured. It is not for running the app — it is for the image
  build, where unpacking torch on a 2 GB box is what gets killed first.

---

# Free deployment: Hugging Face Spaces + Vercel

The whole platform, both modes, at no cost.

## Why this pairing

The binding constraint is memory. With the model and index loaded the API holds
**~743 MB resident** — PyTorch is 490 MB on disk before a single weight is read.

| Host | Free RAM | Verdict |
|---|---|---|
| **HF Spaces (CPU basic)** | ~16 GB | fits with room to spare |
| Render free | 512 MB | **OOM**, ~45% over |
| Fly.io free | 256 MB | no |

Render would mean replacing PyTorch with ONNX Runtime to fit. That is real work
on the embedding path — the component every number in
[benchmark_report.md](benchmark_report.md) depends on — to save a bill that is
zero either way. Spaces needs no change to the retrieval core, so Recall 0.962
and MRR 0.878 stay provably the numbers the repo reports.

Spaces also sleeps after ~48 hours idle rather than 15 minutes, which matters
when the URL is in a job application.

## Step 1 — the backend on Spaces

Create a Space: **SDK = Docker**, hardware = CPU basic (free), visibility public.

Add `README.md` front-matter **at the repository root of the Space** — Spaces
reads its configuration from there:

```yaml
---
title: RAG Evaluation Platform
emoji: 🔍
colorFrom: indigo
colorTo: gray
sdk: docker
app_port: 8000
---
```

`app_port: 8000` matches the `EXPOSE` in the `Dockerfile`. Without it Spaces
looks for 7860 and the Space never becomes healthy.

Push the repository to the Space remote:

```bash
git remote add space https://huggingface.co/spaces/<user>/<space-name>
git push space main
```

Then set two **Space secrets** (Settings → Variables and secrets):

| Name | Value |
|---|---|
| `GROQ_API_KEY` | your key — a *secret*, not a variable, so it is not shown in the UI |
| `ALLOWED_ORIGINS` | `https://<your-app>.vercel.app` (fill in after step 2, then restart) |

The build takes several minutes: it installs PyTorch, downloads the embedding
model and builds the 148-chunk index, all at image-build time. That is
deliberate — it means the first visitor waits for none of it.

## Step 2 — the frontend on Vercel

```bash
cd frontend
vercel            # first run links the project
vercel --prod
```

Set the **root directory to `frontend/`** in the Vercel project, and one
environment variable:

```
NEXT_PUBLIC_API_URL=https://<user>-<space-name>.hf.space
```

No trailing slash. It is inlined at build time, so changing it needs a rebuild,
not a restart.

Then go back and set `ALLOWED_ORIGINS` on the Space to the Vercel URL, and
restart the Space. The two only know each other through these two variables;
getting them wrong is the only way this fails.

## Step 3 — verify, in this order

```bash
API=https://<user>-<space-name>.hf.space

curl -s "$API/health"        # process up
curl -s "$API/health/deep"   # index present, key set, disk free
curl -s "$API/config"        # expect 148 indexed_chunks — 0 means no index
curl -s "$API/evaluation?top_k=5&retriever=dense" | head -c 200
```

Then the CORS check, which is the failure that looks like a frontend bug:

```bash
curl -sD- -o /dev/null -X POST "$API/query" \
  -H 'Content-Type: application/json' \
  -H "Origin: https://<your-app>.vercel.app" \
  -d '{"question":"What is the TCP three-way handshake?"}' \
  | grep -i access-control-allow-origin
```

No header means the browser blocks a response `curl` sees as a 200.

## What this costs you

**Uploads do not survive a restart.** A free Space has an ephemeral filesystem,
so uploaded documents, `documents.db` and rebuilt indexes are lost when the
Space restarts or rebuilds. Concretely:

| Surface | On a free Space |
|---|---|
| Query, Evaluation, Benchmarks, Overview, Settings, About | permanent — the benchmark corpus is baked into the image |
| Workspace upload → index → query | works, until the next restart |

The benchmark corpus is unaffected because it is built into the image rather
than written to a volume. Persistent storage is a paid Spaces add-on if the
Workspace half ever needs to outlive a restart.

## What Lambda cannot do

Recorded because the template above is still in the repository and looks
deployable:

1. **It routes three endpoints.** `aws/template.yaml` declares `HttpApi` events
   for `/query`, `/health` and `/metrics` only. `/documents`, `/corpora`,
   `/queue`, `/evaluation`, `/benchmarks`, `/config`, `/settings`,
   `/health/deep` and `/stream` would all 404.
2. **The indexing worker never starts.** `aws/lambda_handler.py` sets
   `lifespan="off"`, and the lifespan is what calls `start_indexing_worker()`.
   An upload would return its 202 and sit at `QUEUED` for ever. The setting is
   correct for Lambda — a background thread cannot outlive an invocation — which
   is the point: this workload no longer suits the host.
3. **Nothing can write.** `INDEX_DIR` is `BASE_DIR / "index"`, which on Lambda is
   the read-only `/var/task`, so SQLite and every index rebuild fail.

Lambda remains a good fit for the query-only service it was written for. Making
it fit the whole platform means routing the missing endpoints, moving state to
EFS or S3, and running the worker somewhere that persists — at which point a
container host is the simpler answer.
