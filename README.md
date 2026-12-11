# Q-Meter: Post-Quantum Migration for Constrained Meter–Gateway Links

A local Python research application for exploring authenticated migration from X25519 and Ed25519 to ML-KEM-768 and ML-DSA-65.

## Start

Extract the ZIP. On Windows, install Python 3.11 to 3.14 and double-click **Start_Q-Meter_Windows.bat** in the extracted folder. Leave its terminal window open while using the app.

To start manually from the extracted **Q-Meter** folder:

    python -m venv .venv

On Windows PowerShell:

    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe app.py --open

On macOS and Linux:

    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python app.py --open

The launcher checks an actual PQC exchange before opening the app, records startup errors in Q-Meter-startup.log, and prints the exact URL. The default address is http://127.0.0.1:8765. If another process occupies that port, the Windows launcher opens a free local port. For a manual start, add --port 8877 to select a different port. Open the URL printed in the terminal, rather than opening index.html directly. Press Ctrl+C to stop the server. After dependencies are installed, the application runs locally without external APIs or browser asset downloads.

## Explore

- **Live exchange** runs the chosen classical, dual-mode or PQC-only case. Each press of Next advances Python by one flight. Play advances the same session automatically. When the gateway accepts telemetry you can see the decoded reading. Run all six scenarios to check the policy matrix in one click. Try an old meter after retirement to see policy rejection.
- **Link simulator** runs seeded, paired stop-and-wait simulations. Adjust rate, fragment payload, loss, wait, deadline, attempt cap, seed and trial count. Sweep link margins to see a clickable PQC feasibility map.
- **Fleet & device** applies the latest link model to three rollout policies and summarizes modeled scratch and flash budgets.
- **Evidence** runs local protocol, nonce and signed update-manifest checks with inert fixtures. Export evidence downloads the current exchange, simulations and test results as JSON.

## Interpret the outputs

The Python runtime executes cryptography against synthetic, in-process meter and gateway roles. The protocol is an experimental harness using standardized primitives. Link timing, fleet rollout, device footprints and energy are model outputs. The evidence suite includes a local vector adapter check. MCU builds, bench measurements and official NIST ACVP results remain separate validation work.

The constrained setting uses 9.6 kb/s, a 96-byte payload cap, 8% loss, three attempts and an 11 s deadline, with 2,500 trials per profile at seed 20271207. It reproduces 99.56% on-time classical service and 93.80% PQC service under this model.
