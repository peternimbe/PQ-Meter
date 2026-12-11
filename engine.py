"""Meter–gateway research harness and link model adapted from the executed notebook."""
import hashlib
import re
import hmac
import json
import math
import os
import secrets
import struct
from dataclasses import dataclass, asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import cryptography
import numpy as np
import pandas as pd
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa, mlkem, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SEED = 20271207
LINK_RUNS = 2500
CLASSICAL, PQ = 1, 2
LABEL = {CLASSICAL: "Classical", PQ: "PQC"}
TELEMETRY = json.dumps({"meter_id": "demo-01", "energy_wh": 1842},
                       separators=(",", ":")).encode()


class Rejected(Exception):
    pass

METER_ID, GATEWAY_ID = b"meter-demo-01", b"gateway-demo-01"
VERSION = 1
SHARE_SIZE = {CLASSICAL: (32, 32), PQ: (1184, 1088)}
SIG_SIZE = {CLASSICAL: 64, PQ: 3309}

def pack(kind, profile, *fields):
    return bytes((VERSION, kind, profile)) + b"".join(
        struct.pack(">H", len(field)) + field for field in fields)

def unpack(wire, kind, profile, count):
    if len(wire) > 8192 or wire[:3] != bytes((VERSION, kind, profile)):
        raise Rejected("invalid header")
    fields, pos = [], 3
    for _ in range(count):
        if pos + 2 > len(wire):
            raise Rejected("invalid record length")
        size = int.from_bytes(wire[pos:pos+2], "big")
        pos += 2
        if pos + size > len(wire):
            raise Rejected("invalid record length")
        fields.append(wire[pos:pos+size])
        pos += size
    if pos != len(wire):
        raise Rejected("unexpected trailing data")
    return fields

def lengths(fields, *expected):
    if tuple(map(len, fields)) != expected:
        raise Rejected("invalid field length")

def digest(*parts):
    return hashlib.sha256(b"".join(parts)).digest()

def signature_text(role, transcript):
    return b"HTH27-signature/v1/" + role + b"/" + transcript

def authenticate(public_key, signature, role, transcript):
    try:
        public_key.verify(signature, signature_text(role, transcript))
    except InvalidSignature as exc:
        raise Rejected(role.decode() + " signature rejected") from exc

def derive(secret, transcript):
    material = HKDF(algorithm=hashes.SHA256(), length=96, salt=transcript,
                    info=b"HTH27/demo-session/v1").derive(secret)
    return material[:32], material[32:64], material[64:]

def confirm(key, role, transcript):
    return hmac.digest(key, b"HTH27-confirm/v1/" + role + b"/" + transcript, "sha256")

def require_tag(received, computed, role):
    if not hmac.compare_digest(received, computed):
        raise Rejected(role + " confirmation rejected")

def respond_share(profile, share):
    if profile == CLASSICAL:
        private = x25519.X25519PrivateKey.generate()
        secret = private.exchange(x25519.X25519PublicKey.from_public_bytes(share))
        return secret, private.public_key().public_bytes_raw()
    return mlkem.MLKEM768PublicKey.from_public_bytes(share).encapsulate()

def recover(profile, private, share):
    if profile == CLASSICAL:
        return private.exchange(x25519.X25519PublicKey.from_public_bytes(share))
    return private.decapsulate(share)

def flip(blob):
    return bytes((blob[0] ^ 1,)) + blob[1:]

@dataclass
class Endpoint:
    keys: dict
    peer_keys: dict

def provision():
    def identity():
        return {CLASSICAL: ed25519.Ed25519PrivateKey.generate(),
                PQ: mldsa.MLDSA65PrivateKey.generate()}
    meter, gateway = identity(), identity()
    return (Endpoint(meter, {p: k.public_key() for p, k in gateway.items()}),
            Endpoint(gateway, {p: k.public_key() for p, k in meter.items()}))

class Meter:
    def __init__(self, endpoint, profile):
        self.endpoint, self.profile = endpoint, profile

    def hello(self):
        key_type = x25519.X25519PrivateKey if self.profile == CLASSICAL else mlkem.MLKEM768PrivateKey
        self.ephemeral = key_type.generate()
        self.m1 = pack(1, self.profile, METER_ID, GATEWAY_ID, secrets.token_bytes(32),
                       self.ephemeral.public_key().public_bytes_raw())
        return self.m1

    def authenticate_gateway(self, m2, *, confirm_key_corruption=False):
        p = self.profile
        nonce, share, sig = unpack(m2, 2, p, 3)
        lengths((nonce, share, sig), 32, SHARE_SIZE[p][1], SIG_SIZE[p])
        t0 = digest(self.m1, pack(2, p, nonce, share))
        authenticate(self.endpoint.peer_keys[p], sig, b"gateway", t0)
        meter_signature = self.endpoint.keys[p].sign(signature_text(b"meter", digest(t0, sig)))
        self.transcript = digest(t0, sig, meter_signature)
        secret = recover(p, self.ephemeral, share)
        if confirm_key_corruption:
            secret = flip(secret)
        meter_key, self.gateway_key, self.aead_key = derive(secret, self.transcript)
        return pack(3, p, meter_signature, confirm(meter_key, b"meter", self.transcript))

    def confirm_gateway(self, m4):
        (tag,) = unpack(m4, 4, self.profile, 1)
        lengths((tag,), 32)
        require_tag(tag, confirm(self.gateway_key, b"gateway", self.transcript), "gateway")
    def encrypt_reading(self):
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(self.aead_key).encrypt(nonce, TELEMETRY, self.transcript)
        return pack(5, self.profile, nonce, ciphertext)

class Gateway:
    def __init__(self, endpoint, allowed, history):
        self.endpoint, self.allowed, self.history = endpoint, allowed, history

    def respond(self, m1):
        if len(m1) < 3:
            raise Rejected("invalid header")
        p = m1[2]
        if p not in self.allowed:
            raise Rejected("profile rejected by gateway policy")
        meter, gateway, nonce, share = unpack(m1, 1, p, 4)
        if (meter, gateway) != (METER_ID, GATEWAY_ID):
            raise Rejected("unknown endpoint identity")
        lengths((nonce, share), 32, SHARE_SIZE[p][0])
        self.hello_id = digest(m1)
        if self.hello_id in self.history:
            raise Rejected("replayed accepted hello")
        self.profile = p
        self.secret, response = respond_share(p, share)
        self.nonce = secrets.token_bytes(32)
        self.t0 = digest(m1, pack(2, p, self.nonce, response))
        self.signature = self.endpoint.keys[p].sign(signature_text(b"gateway", self.t0))
        return pack(2, p, self.nonce, response, self.signature)

    def authenticate_meter(self, m3):
        p = self.profile
        sig, tag = unpack(m3, 3, p, 2)
        lengths((sig, tag), SIG_SIZE[p], 32)
        authenticate(self.endpoint.peer_keys[p], sig, b"meter", digest(self.t0, self.signature))
        self.transcript = digest(self.t0, self.signature, sig)
        meter_key, gateway_key, self.aead_key = derive(self.secret, self.transcript)
        require_tag(tag, confirm(meter_key, b"meter", self.transcript), "meter")
        return pack(4, p, confirm(gateway_key, b"gateway", self.transcript))

    def receive(self, m5):
        nonce, ciphertext = unpack(m5, 5, self.profile, 2)
        lengths((nonce, ciphertext), 12, len(TELEMETRY) + 16)
        if self.hello_id in self.history:
            raise Rejected("replayed accepted hello")
        try:
            reading = AESGCM(self.aead_key).decrypt(nonce, ciphertext, self.transcript)
        except InvalidTag as exc:
            raise Rejected("telemetry integrity rejected") from exc
        if len(self.history) >= 1024:
            # This lab cache is intentionally bounded. Real devices need a replay-state policy.
            del self.history[next(iter(self.history))]
        self.history[self.hello_id] = None
        return reading

def session(meter_keys, gateway_keys, profile, allow, history=None, *,
            fixture=None, previous_hello=None):
    meter = Meter(meter_keys, profile)
    gateway = Gateway(gateway_keys, allow, history if history is not None else {})
    records = []

    def transit(record):
        records.append(len(record))
        return memoryview(record).tobytes()

    start = perf_counter_ns()
    try:
        m1 = meter.hello()
        if fixture == "unknown_device":
            _, g, nonce, share = unpack(m1, 1, profile, 4)
            m1 = pack(1, profile, b"unregistered", g, nonce, share)
        if fixture == "reused_hello":
            m1 = previous_hello
        if fixture == "short_record":
            m1 = m1[:-1]
        if fixture == "changed_profile":
            m1 = m1[:2] + bytes((CLASSICAL,)) + m1[3:]
        m2 = gateway.respond(transit(m1))
        m3 = meter.authenticate_gateway(transit(m2), confirm_key_corruption=(fixture == "key_mismatch"))
        m4 = gateway.authenticate_meter(transit(m3))
        if fixture == "changed_confirmation":
            m4 = m4[:-1] + flip(m4[-1:])
        meter.confirm_gateway(transit(m4))
        handshake_ms = (perf_counter_ns() - start) / 1e6
        m5 = meter.encrypt_reading()
        if fixture == "corrupted_reading":
            m5 = m5[:-1] + flip(m5[-1:])
        accepted = gateway.receive(transit(m5))
        assert accepted == TELEMETRY
    except Rejected as error:
        return {"status": str(error), "bytes": records}
    return {"status": "accepted", "bytes": records, "hello": m1,
            "handshake_ms": handshake_ms, "total_ms": (perf_counter_ns()-start)/1e6}

@dataclass(frozen=True)
class Link:
    name: str
    bps: int
    payload: int
    loss: float
    wait_ms: float
    deadline_s: float
    attempts: int = 3
    overhead: int = 16
    active_mw: float = 110

CLEAN = Link("Clean reference", 128_000, 240, .01, 2, 2)
CONSTRAINED = Link("Constrained reference", 9600, 96, .08, 5, 11)
SERVICE_GATE = .95

def fragments(record_sizes, payload):
    return np.array([min(payload, size-offset)
                     for size in record_sizes for offset in range(0, size, payload)])

def wilson(count, n, z=1.959964):
    mean = count / n
    denom = 1 + z*z/n
    center = (mean + z*z/(2*n))/denom
    radius = z * math.sqrt(mean*(1-mean)/n + z*z/(4*n*n))/denom
    return max(0, center-radius), min(1, center+radius)

def link_trials(link, records, n=LINK_RUNS, seed=SEED, max_fragments=None):
    payload = fragments(records, link.payload)
    frame_bytes = payload + link.overhead
    duration = 8 * frame_bytes / link.bps + link.wait_ms / 1000
    # Draw a common tape with the same row stride when comparing profiles.
    width = len(payload) if max_fragments is None else max_fragments
    rng = np.random.default_rng(seed)
    success_tape = rng.random((n, width, link.attempts))[:, :len(payload), :] >= link.loss
    frame_ok = np.any(success_tape, axis=2)
    attempts = np.where(frame_ok, np.argmax(success_tape, axis=2) + 1, link.attempts)
    reached = np.column_stack((np.ones(n, dtype=bool), np.logical_and.accumulate(frame_ok[:, :-1], axis=1)))
    completed = frame_ok.all(axis=1)
    actual_attempts = attempts * reached
    seconds = (actual_attempts * duration).sum(axis=1)
    return pd.DataFrame({
        "complete": completed, "on_time": completed & (seconds <= link.deadline_s),
        "elapsed_s": seconds, "wire_bytes": (actual_attempts * frame_bytes).sum(axis=1),
        "retries": ((attempts - 1) * reached).sum(axis=1),
        "energy_proxy_mJ": seconds * link.active_mw,
    })

def assess(link, profile, *, n=LINK_RUNS, seed=SEED):
    parts = fragments(wire[profile], link.payload)
    width = len(fragments(wire[PQ], link.payload))
    data = link_trials(link, wire[profile], n=n, seed=seed, max_fragments=width)
    lower, upper = wilson(data.on_time.sum(), n)
    success = data.loc[data.complete, "elapsed_s"]
    return {"link": link.name, "profile": LABEL[profile], "trials": n, "fragments": len(parts),
            "deadline_s": link.deadline_s,
            "zero_loss_s": (8*(parts + link.overhead)/link.bps + link.wait_ms/1000).sum(),
            "complete_pct": 100 * data.complete.mean(),
            "analytic_complete_pct": 100 * (1-link.loss**link.attempts)**len(parts),
            "on_time_pct": 100 * data.on_time.mean(), "CI low %": 100 * lower, "CI high %": 100 * upper,
            "completed median s": success.median(), "completed P95 s": success.quantile(.95),
            "avg attempted bytes": data.wire_bytes.mean(),
            "avg retries": data.retries.mean(), "avg link proxy mJ": data.energy_proxy_mJ.mean()}, data



@dataclass(frozen=True)
class JudgeChallenge:
    role: str
    nonce: bytes
    build_digest: str
    expires_at: float

    def signed_bytes(self):
        assert self.role in ("meter", "gateway")
        return b"HTH27/JUDGE/v1\0" + self.role.encode() + b"\0" + bytes.fromhex(self.build_digest) + self.nonce

def judge_verify(challenge, signature, trusted, expected_build, consumed, now):
    if now >= challenge.expires_at or challenge.nonce in consumed:
        return False
    if challenge.build_digest != expected_build:
        return False
    try:
        trusted.verify(signature, challenge.signed_bytes())
    except InvalidSignature:
        return False
    consumed.add(challenge.nonce)
    return True



def update_manifest(device_model, sequence, payload):
    fields = {"model": device_model, "sequence": sequence, "sha256": hashlib.sha256(payload).hexdigest()}
    return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()

def accept_candidate(record, payload, signature, public, receiver_model, installed_sequence):
    try:
        public.verify(signature, b"HTH27/UPDATE/v1\0" + record)
    except InvalidSignature:
        return "signature rejected", installed_sequence
    fields = json.loads(record)
    if fields["model"] != receiver_model:
        return "wrong target", installed_sequence
    if fields["sequence"] <= installed_sequence:
        return "sequence rejected", installed_sequence
    if not hmac.compare_digest(fields["sha256"], hashlib.sha256(payload).hexdigest()):
        return "payload digest rejected", installed_sequence
    return "accepted", fields["sequence"]



import re

acvp_specs = [
    ("ML-KEM-768", "ML-KEM-keyGen-FIPS203", ("d", "z"), "ek", mlkem.MLKEM768PrivateKey),
    ("ML-DSA-65", "ML-DSA-keyGen-FIPS204", ("seed",), "pk", mldsa.MLDSA65PrivateKey),
]

def compare_keygen(document, parameter_set, seeds, result_field, constructor):
    if isinstance(document, list):
        document = next(item for item in document if "testGroups" in item)
    rows = []
    for group in document["testGroups"]:
        if group.get("parameterSet") != parameter_set:
            continue
        for test in group["tests"]:
            seed = b"".join(bytes.fromhex(test[field]) for field in seeds)
            actual = constructor.from_seed_bytes(seed).public_key().public_bytes_raw()
            expected = bytes.fromhex(test[result_field])
            assert len(actual) == len(expected)
            rows.append({"parameter set": parameter_set, "tgId": group["tgId"], "tcId": test["tcId"],
                         "matches expected public key": hmac.compare_digest(actual, expected)})
    if not rows:
        raise ValueError(f"No test cases for {parameter_set}")
    return rows

def load_pinned_acvp(directory, pin):
    if not re.fullmatch(r"[a-f0-9]{40}", pin["commit"]):
        raise ValueError("Supply a full reviewed Git commit hash")
    results = []
    for parameter_set, name, seeds, field, constructor in acvp_specs:
        rel = f"{name}/internalProjection.json"
        data = (Path(directory) / rel).read_bytes()
        actual_hash = hashlib.sha256(data).hexdigest()
        if not hmac.compare_digest(actual_hash, pin["sha256"][rel]):
            raise ValueError(f"Vector hash mismatch for {rel}")
        document = json.loads(data)
        rows = compare_keygen(document, parameter_set, seeds, field, constructor)
        results.extend(dict(row, commit=pin["commit"], sha256=actual_hash) for row in rows)
    return pd.DataFrame(results)

def adapter_self_test():
    rows = []
    documents = {}
    for parm, vector_name, seeds, field, typ in acvp_specs:
        parts = [hashlib.sha256(f"HTH27 local adapter {parm}/{name}".encode()).digest() for name in seeds]
        raw_pk = typ.from_seed_bytes(b"".join(parts)).public_key().public_bytes_raw()
        inputs = dict(zip(seeds, [part.hex() for part in parts]))
        fixture = {"testGroups": [{"parameterSet": parm, "tgId": 1,
                                    "tests": [dict(inputs, tcId=1, **{field: raw_pk.hex()}),
                                              dict(inputs, tcId=2, **{field: flip(raw_pk).hex()})]}]}
        documents[vector_name] = fixture
        verdicts = compare_keygen(fixture, parm, seeds, field, typ)
        assert [v["matches expected public key"] for v in verdicts] == [True, False]
        rows.append({"parameter set": parm, "matching fixture": "pass", "altered answer rejected": "pass",
                     "fixture provenance": "local adapter test only"})
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix="hth27-vector-self-test-") as temp:
        local_directory = Path(temp)
        fixture_pin = {"commit": "0" * 40, "sha256": {}}
        for directory_name, document in documents.items():
            rel = f"{directory_name}/internalProjection.json"
            path = local_directory / rel
            path.parent.mkdir()
            raw = json.dumps(document).encode()
            path.write_bytes(raw)
            fixture_pin["sha256"][rel] = hashlib.sha256(raw).hexdigest()
        matched = load_pinned_acvp(local_directory, fixture_pin)
        assert matched["matches expected public key"].tolist() == [True, False, True, False]
        fixture_pin["sha256"][rel] = "0" * 64
        try:
            load_pinned_acvp(local_directory, fixture_pin)
        except ValueError as error:
            assert "hash mismatch" in str(error)
        else:
            raise AssertionError("Altered vector pin was accepted")
    print("Local vector file SHA-256 pin and mismatch rejection passed.")
    return pd.DataFrame(rows)



# Stable reference sizes used by the model; live exchanges verify these on demand.
wire = {CLASSICAL: (103, 137, 103, 37, 74), PQ: (1255, 4438, 3348, 37, 74)}
FLIGHTS = [
    ("Meter hello", "meter", "Sends the requested profile, a fresh nonce and a key share."),
    ("Gateway authentication", "gateway", "Returns key material and signs the exchange transcript."),
    ("Meter authentication", "meter", "Signs the transcript and confirms possession of the shared secret."),
    ("Gateway confirmation", "gateway", "Confirms both sides derived the same session keys."),
    ("Encrypted telemetry", "meter", "Delivers an authenticated reading under AES-256-GCM."),
]
DENIED = "profile rejected by gateway policy"
CASES = [
    ("Classical baseline", CLASSICAL, {CLASSICAL}, "accepted"),
    ("Meter upgraded first", PQ, {CLASSICAL}, DENIED),
    ("Dual mode · classical meter", CLASSICAL, {CLASSICAL, PQ}, "accepted"),
    ("Dual mode · PQ meter", PQ, {CLASSICAL, PQ}, "accepted"),
    ("PQC-only · PQ meter", PQ, {PQ}, "accepted"),
    ("PQC-only · classical meter", CLASSICAL, {PQ}, DENIED),
]
PRESETS = {"clean": CLEAN, "constrained": CONSTRAINED,
           "mitigated": replace(CONSTRAINED, name="Larger fragments", payload=144)}

def case_catalog():
    return [
        {"id": i, "name": title, "profile": LABEL[profile],
         "policy": " + ".join(LABEL[p] for p in sorted(allow)), "expected": expected}
        for i, (title, profile, allow, expected) in enumerate(CASES)
    ]

def run_case(case_id):
    _, profile, allow, expected = CASES[case_id]
    meter, gateway = provision()
    result = session(meter, gateway, profile, allow)
    if result["status"] != expected:
        raise RuntimeError("Observed outcome did not match the selected scenario.")
    sizes = result["bytes"]
    if expected == "accepted" and tuple(sizes) != wire[profile]:
        raise RuntimeError("Live record sizes differ from the reference model.")
    steps = [
        {"title": label, "sender": sender, "detail": detail, "bytes": size}
        for (label, sender, detail), size in zip(FLIGHTS, sizes)
    ]
    if expected == DENIED:
        steps.append({"title": "Profile rejected", "sender": "gateway",
                      "detail": "The gateway refused the offered profile. The session stopped before authentication.",
                      "bytes": 0, "rejected": True})
    return {**case_catalog()[case_id], "outcome": result["status"], "steps": steps,
            "records": len(sizes), "bytes": sum(sizes),
            "handshake_ms": result.get("handshake_ms"), "total_ms": result.get("total_ms")}

def simulate(link, n, seed, include_fleet=True):
    results, traces = {}, {}
    for profile in (CLASSICAL, PQ):
        summary, trace = assess(link, profile, n=n, seed=seed)
        result = {key: (float(value) if isinstance(value, np.floating) else int(value)
                         if isinstance(value, np.integer) else value) for key, value in summary.items()}
        for key, value in result.items():
            if isinstance(value, float) and not math.isfinite(value):
                result[key] = None
        # Include aborted trials in the denominator of the cumulative service curve.
        elapsed = np.sort(trace.loc[trace.complete, "elapsed_s"].to_numpy())
        chart_end = link.deadline_s * 1.25
        x = np.linspace(0, chart_end, 91)
        y = np.searchsorted(elapsed, x, side="right") * 100 / n
        crossing = int(np.searchsorted(x, link.deadline_s))
        x = np.insert(x, crossing, link.deadline_s)
        y = np.insert(y, crossing, result["on_time_pct"])
        result["curve"] = [[round(float(a), 4), round(float(b), 4)] for a, b in zip(x, y)]
        results[LABEL[profile]], traces[LABEL[profile]] = result, trace
    c, p = traces["Classical"].on_time, traces["PQC"].on_time
    mitigation = []
    for name, variant in [
        ("Higher rate", replace(link, bps=round(link.bps * 1.25))),
        ("Larger payload", replace(link, payload=round(link.payload * 1.5))),
        ("Extra attempt", replace(link, attempts=link.attempts + 1)),
    ]:
        outcome, _ = assess(variant, PQ, n=n, seed=seed)
        mitigation.append({"name": name, "rate": variant.bps, "payload": variant.payload,
                           "attempts": variant.attempts, "on_time": float(outcome["on_time_pct"]),
                           "ci_low": float(outcome["CI low %"]),
                           "bytes": float(outcome["avg attempted bytes"])})
    data = {"link": asdict(link), "seed": seed, "trials": n, "profiles": results,
            "paired": {"classical_only": int((c & ~p).sum()), "pqc_only": int((p & ~c).sum())},
            "mitigations": mitigation}
    if include_fleet:
        data["fleet"] = fleet_summary(results)
    return data

def fleet_summary(results):
    ready = np.clip(np.rint(np.random.default_rng(SEED+10).normal(8, 3.1, 120)), 1, 17)
    rows = []
    for name, start, pq_start, retire in [
        ("Meter first", 1, 9, 9), ("Coordinated day 9", 9, 9, 9), ("Staged through day 11", 3, 3, 12)
    ]:
        classical, post_quantum = 0, 0
        daily = []
        for day in range(1, 22):
            attempt = np.maximum(ready, start) <= day
            a = int((~attempt).sum()) * 4 if day < retire else 0
            b = int(attempt.sum()) * 4 if day >= pq_start else 0
            classical += a
            post_quantum += b
            daily.append([day, 100*(a+b)/(len(ready)*4)])
        total = 120 * 21 * 4
        rows.append({"name": name, "requests": total, "denied": total-classical-post_quantum,
                     "compatibility": 100*(classical+post_quantum)/total,
                     "classical": 100*classical/total,
                     "service": (classical*results["Classical"]["on_time_pct"] +
                                 post_quantum*results["PQC"]["on_time_pct"])/total,
                     "daily": daily})
    return rows

def resource_summary():
    out = []
    for label, ram, flash, system_ram, system_flash in [
        ("Tight", 48, 128, 26, 80), ("Mid-range", 96, 256, 36, 122), ("Roomier", 192, 512, 60, 200)
    ]:
        for profile, verify_key, scratch, code in [(CLASSICAL, 32, 8, 24), (PQ, 1952, 24, 86)]:
            a,b,c,d,e = wire[profile]
            reserve = max(a,c,e) + max(b,d) + verify_key
            scratch_capacity = ram-system_ram-reserve/1024
            code_capacity = flash-system_flash
            out.append({"target": label, "profile": LABEL[profile], "scratch": scratch_capacity,
                        "required_scratch": scratch, "flash": code_capacity, "required_flash": code,
                        "reserve": reserve, "fits": scratch_capacity >= scratch and code_capacity >= code})
    return out

def evidence_suite():
    meter, gateway = provision()
    wrong_meter, wrong_gateway = provision()
    history = {}
    baseline = session(meter, gateway, PQ, {PQ}, history)
    checks = []
    for name, m, g, fixture, expected in [
        ("Unknown meter", meter, gateway, "unknown_device", "unknown endpoint identity"),
        ("Untrusted meter key", Endpoint(wrong_meter.keys, meter.peer_keys), gateway, None, "meter signature rejected"),
        ("Untrusted gateway key", meter, Endpoint(wrong_gateway.keys, gateway.peer_keys), None, "gateway signature rejected"),
        ("Replay of accepted hello", meter, gateway, "reused_hello", "replayed accepted hello"),
        ("Truncated record", meter, gateway, "short_record", "invalid record length"),
        ("Disallowed profile", meter, gateway, "changed_profile", DENIED),
        ("Unequal session keys", meter, gateway, "key_mismatch", "meter confirmation rejected"),
        ("Invalid confirmation", meter, gateway, "changed_confirmation", "gateway confirmation rejected"),
        ("Invalid telemetry integrity", meter, gateway, "corrupted_reading", "telemetry integrity rejected"),
    ]:
        outcome = session(m, g, PQ, {PQ}, history, fixture=fixture, previous_hello=baseline["hello"])["status"]
        checks.append({"group":"Protocol", "name":name, "outcome":outcome, "pass":outcome==expected})
    for role in ("meter", "gateway"):
        signer = mldsa.MLDSA65PrivateKey.generate()
        build = hashlib.sha256(role.encode()).hexdigest()
        challenge = JudgeChallenge(role, secrets.token_bytes(32), build, 30)
        signed = signer.sign(challenge.signed_bytes())
        seen = set()
        for name, sig, pinned, clock, expected in [
            ("Wrong build", signed, "00"*32, 2, False), ("Wrong signature", flip(signed), build, 2, False),
            ("Expired challenge", signed, build, 31, False), ("Fresh challenge", signed, build, 2, True),
            ("Replayed challenge", signed, build, 3, False),
        ]:
            passed = judge_verify(challenge, sig, signer.public_key(), pinned, seen, clock)
            checks.append({"group":"Nonce", "name":f"{role.title()} · {name}",
                           "outcome":"Accepted" if passed else "Rejected", "pass":passed==expected})
    signer = mldsa.MLDSA65PrivateKey.generate()
    payload = b"Q-Meter inert update fixture"
    installed = 10
    for name, target, revision, body, corrupt, expected in [
        ("Altered payload", "Meter-A", 11, payload + b"!", False, "payload digest rejected"),
        ("Wrong device model", "Meter-B", 12, payload, False, "wrong target"),
        ("Old revision", "Meter-A", 10, payload, False, "sequence rejected"),
        ("Bad signature", "Meter-A", 11, payload, True, "signature rejected"),
        ("Authorized revision", "Meter-A", 11, payload, False, "accepted"),
        ("Repeated revision", "Meter-A", 11, payload, False, "sequence rejected"),
    ]:
        record = update_manifest(target, revision, payload)
        sig = signer.sign(b"HTH27/UPDATE/v1\0" + record)
        outcome, installed = accept_candidate(record, body, flip(sig) if corrupt else sig,
                                               signer.public_key(), "Meter-A", installed)
        checks.append({"group":"Update", "name":name, "outcome":outcome, "pass":outcome==expected})
    return checks


def sweep(link, n, seed):
    rates = sorted({max(4800, min(256000, round(link.bps * ratio))) for ratio in (.5, .75, 1, 1.25, 1.5, 2)})
    loss_levels = sorted({max(0, min(.30, round(link.loss + offset, 3)))
                          for offset in (-.08, -.04, 0, .04, .08, .12)})
    values = [
        [float(assess(replace(link, bps=rate, loss=loss), PQ, n=n, seed=seed)[0]["on_time_pct"])
         for rate in rates]
        for loss in loss_levels
    ]
    return {"link": asdict(link), "rates": rates, "losses": loss_levels,
            "values": values, "trials_per_cell": n, "seed": seed}


class LiveExchange:
    """A running exchange that advances one cryptographic flight at a time."""

    def __init__(self, case_id):
        _, self.profile, allow, self.expected = CASES[case_id]
        self.case_id = case_id
        meter_keys, gateway_keys = provision()
        self.meter = Meter(meter_keys, self.profile)
        self.gateway = Gateway(gateway_keys, allow, {})
        self.steps = []
        self.outcome = "in progress"
        self.cpu_ms = 0.0
        self.handshake_ms = None
        self.record = None
        self.telemetry = None

    def advance(self):
        if self.outcome != "in progress":
            return
        index = len(self.steps)
        start = perf_counter_ns()
        try:
            if index == 0:
                self.record = self.meter.hello()
            elif index == 1:
                self.record = self.gateway.respond(self.record)
            elif index == 2:
                self.record = self.meter.authenticate_gateway(self.record)
            elif index == 3:
                self.record = self.gateway.authenticate_meter(self.record)
                self.meter.confirm_gateway(self.record)
            elif index == 4:
                self.record = self.meter.encrypt_reading()
                reading = self.gateway.receive(self.record)
                if reading != TELEMETRY:
                    raise RuntimeError("The gateway returned an unexpected reading.")
                self.telemetry = json.loads(reading)
                self.outcome = "accepted"
            label, sender, detail = FLIGHTS[index]
            if len(self.record) != wire[self.profile][index]:
                raise RuntimeError("Live record size differs from the reference model.")
            self.steps.append({"title": label, "sender": sender, "detail": detail,
                               "bytes": len(self.record), "ms": (perf_counter_ns()-start)/1e6})
        except Rejected as error:
            self.outcome = str(error)
            self.steps.append({"title": "Profile rejected", "sender": "gateway",
                               "detail": "The gateway ended the exchange: " + self.outcome + ".",
                               "bytes": 0, "rejected": True, "ms": (perf_counter_ns()-start)/1e6})
        self.cpu_ms += self.steps[-1]["ms"]
        if index == 3 and self.outcome == "in progress":
            self.handshake_ms = self.cpu_ms
        if self.outcome != "in progress":
            if self.outcome != self.expected:
                raise RuntimeError("Observed outcome did not match the selected scenario.")
            self.record = self.meter = self.gateway = None

    def snapshot(self):
        return {**case_catalog()[self.case_id], "outcome": self.outcome,
                "done": self.outcome != "in progress", "steps": list(self.steps),
                "records": sum(not step.get("rejected", False) for step in self.steps),
                "bytes": sum(step["bytes"] for step in self.steps), "handshake_ms": self.handshake_ms,
                "total_ms": self.cpu_ms, "telemetry": self.telemetry}
