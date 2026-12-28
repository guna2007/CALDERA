# A two-minute incident review

Use [the public recording](https://guna2007.github.io/CALDERA/#/scenarios/cascade) for the first minute. For hands-on feedback, start the local stack and connect to the private console with both tokens before the presentation. Keep tokens off screen.

### 0:00–0:35 · Follow the cascade

Choose **Cascading dependency failure** and press **Play**. Pause after the pool signal. Point out that auth reports connection exhaustion before orders and payments report timeouts. Step through the remaining signals. Explain that timestamps alone would also group unrelated failures. Here the services share a trace and the timeout edges point back to auth.

### 0:35–1:00 · Check the proposed cause

Choose **Jump to result** and **Inspect evidence**. Follow a citation to the independent metric. A full pool corroborates the initiating fault. The runbook suggests what to inspect next. It does not independently establish the cause. Show the four score components. No action is executed on a monitored service.

[Desktop investigation](screenshots/cascade-1440.png) · [Phone investigation](screenshots/cascade-390.png)

### 1:00–1:25 · Withhold an unsupported answer

Open **Ambiguous symptoms**. Two HTTP 503s count as two occurrences of one template. The engine asks for more information because the metric and direct fault are absent. Compare **Model outage**, which preserves the clues and labels the result degraded. The public provider is deterministic in all six recordings.

### 1:25–2:05 · Review a resolution

In the local console, run **Database pool exhaustion**. Explain that a helpful rating alone leaves the knowledge index unchanged. In the review form, enter `orders: connection pool exhaustion`, describe the synthetic resolution, select the fault and metric, check verification and resolution, then submit. A stale revision requires reloading the investigation.

### 2:05–2:30 · Test reuse

Run **Verified cache reuse**. Each dashboard scenario has an isolated environment. This case creates and verifies its own prior incident, then attempts reuse with a second matching incident. It cannot read the previous scenario's feedback. Inspect the cache status, prior ID, deployment and present-day evidence. The offline fallback requires an exact signature. A deployment mismatch blocks reuse.

[Scenario explorer](screenshots/explorer-1440.png) · [Mobile explorer](screenshots/explorer-390.png) · [Mobile overview](screenshots/overview-390.png)
