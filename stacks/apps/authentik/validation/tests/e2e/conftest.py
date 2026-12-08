from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import secrets
import tarfile
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest
from testcontainers.core.container import DockerContainer
from testcontainers.core.image import DockerImage
from testcontainers.core.network import Network
import yaml

from blueprint_data import load_blueprint, resolve_url


HERE = Path(__file__).resolve().parent
APP_ROOT = HERE.parents[2]
BLUEPRINT = APP_ROOT / "blueprints/forward-auth-applications.yaml"
RESOURCE_LABEL = "io.homelab.authentik-test"


def copy_files(container, files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path, data in files.items():
            if isinstance(data, str):
                data = data.encode()
            entry = tarfile.TarInfo(path.lstrip("/"))
            entry.size = len(data)
            entry.mode = 0o644 if path.endswith((".yaml", ".py", ".crt")) else 0o600
            entry.uid = entry.gid = 1000
            archive.addfile(entry, io.BytesIO(data))
    container.put_archive("/", stream.getvalue())


def execute(container, argv, redactions, *, environment=None, user=None):
    __tracebackhide__ = True
    result = container.exec_run(argv, environment=environment, user=user)
    text = re.sub(r"\x1b\[[0-9;]*m", "", result.output.decode(errors="replace"))
    if result.exit_code:
        # Bootstrap logs can contain credentials and OAuth callback URLs.
        safe_lines = [line for line in text.splitlines()
                      if re.match(r"^(?:[a-zA-Z_]+\.)*[a-zA-Z_]*(?:Error|Exception):", line)]
        if not safe_lines:
            for line in text.splitlines():
                try:
                    event = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(event, dict) and "event" in event:
                    safe_lines.append(str(event["event"]))
        message = re.sub(r"https?://\S+", "[URL omitted]", " ".join(safe_lines))
        for secret in redactions:
            message = message.replace(secret, "[redacted]")
        pytest.fail(f"Container command failed ({result.exit_code}): {message}", pytrace=False)
    return text


def run_authentik_command(server, command, redactions):
    __tracebackhide__ = True
    return execute(server, ["ak", "shell", "-c",
        "exec(open('/tmp/authentik_commands.py').read())"], redactions,
        environment={"TEST_COMMAND": command})


@pytest.fixture(scope="session")
def docker_endpoint():
    endpoint = os.environ.get("AUTHENTIK_TEST_DOCKER_HOST")
    if not endpoint:
        pytest.fail("Set AUTHENTIK_TEST_DOCKER_HOST explicitly; Docker context defaults are not used", pytrace=False)
    # Testcontainers' resource reaper also reads DOCKER_HOST during construction.
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("DOCKER_HOST", endpoint)
        environment.delenv("DOCKER_CONTEXT", raising=False)
        yield endpoint


@pytest.fixture
def docker_network(docker_endpoint):
    with Network(docker_network_kw={"internal": True, "labels": {RESOURCE_LABEL: "true"}}) as network:
        yield network


@pytest.fixture
def tls_certificate():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Authentik test only")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("*.example.test")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


@pytest.fixture
def redactions():
    return []


@pytest.fixture
def authentik_stack(docker_network, tls_certificate, redactions):
    run_id = uuid4().hex[:12]
    with ExitStack() as resources:
        def start(role, image, *, command=None, env=None, memory="256m", aliases=(), **kwargs):
            container = DockerContainer(
                image, command=command, env=env, network=docker_network,
                network_aliases=[role, *aliases], name=f"ak-test-{run_id}-{role}",
                labels={RESOURCE_LABEL: "true", "traefik.enable": "false"},
                mem_limit=memory, nano_cpus=1_000_000_000, **kwargs,
            )
            return resources.enter_context(container).get_wrapped_container()

        password = secrets.token_urlsafe(32)
        secret_key = secrets.token_urlsafe(48)
        redactions.extend([password, secret_key])
        start("database", "postgres:16-alpine", memory="512m", env={
            "POSTGRES_USER": "authentik", "POSTGRES_PASSWORD": password, "POSTGRES_DB": "authentik_test",
        })
        start("redis", "redis:7-alpine", command="redis-server --save '' --appendonly no", memory="128m")
        env = {
            "AUTHENTIK_TEST": "disposable", "TEST_PASSWORD": password,
            "AUTHENTIK_POSTGRESQL__HOST": "database", "AUTHENTIK_POSTGRESQL__NAME": "authentik_test",
            "AUTHENTIK_POSTGRESQL__USER": "authentik", "AUTHENTIK_POSTGRESQL__PASSWORD": password,
            "AUTHENTIK_REDIS__HOST": "redis", "AUTHENTIK_SECRET_KEY": secret_key,
            "AUTHENTIK_ERROR_REPORTING__ENABLED": "false", "AUTHENTIK_LOG_LEVEL": "warning",
            "AUTHENTIK_DISABLE_UPDATE_CHECK": "true", "BASE_DOMAIN": "example.test",
        }
        server_image = "authentik/server:2026.5.2@sha256:3ddf09bbf69ded6a9634ecd753a01608d477f811e99bb5ffe9fc2ef7ad1c6581"
        server = start("server", server_image, command="server", env=env, memory="1536m")
        worker = start("worker", server_image, command="worker", env=env, memory="1536m")
        browser_image = resources.enter_context(DockerImage(
            path=str(HERE / "browser"), tag=f"ak-test-browser:{run_id}", clean_up=True))
        browser = start("browser", str(browser_image), memory="1536m", shm_size="256m")
        deadline = time.monotonic() + 300
        readiness = ["python", "-c", "import urllib.request; urllib.request.urlopen('http://server:9000/-/health/ready/', timeout=3)"]
        while browser.exec_run(readiness).exit_code != 0:
            if time.monotonic() >= deadline:
                pytest.fail("Temporary Authentik server did not become ready", pytrace=False)
            time.sleep(3)

        copy_files(server, {"/tmp/authentik_commands.py": (HERE / "authentik_commands.py").read_bytes(),
                            "/tmp/native-blueprint.yaml": BLUEPRINT.read_bytes()})
        output = run_authentik_command(server, "seed", redactions)
        config = next((json.loads(line.removeprefix("AUTHENTIK_CONFIG="))
                       for line in output.splitlines() if line.startswith("AUTHENTIK_CONFIG=")), None)
        if config is None:
            pytest.fail("Authentik seed command did not return configuration", pytrace=False)
        config["human_password"] = password
        redactions.append(config["outpost_token"])
        redactions.extend(user["password"] for user in config["users"].values())

        backend = start("backend", "python:3.12-alpine", memory="64m",
                        command=["python", "-m", "http.server", "8080", "--directory", "/tmp"])
        copy_files(backend, {"/tmp/index.html": "authenticated-test-backend",
                             "/tmp/dashboard-data": "authenticated-test-backend"})
        outpost = start("outpost", "authentik/proxy:2026.5.2@sha256:954fbd562282b46b6c646b0e50bf069d7e31c1139098e44f92eb7d63336c07f8", env={
            "AUTHENTIK_HOST": "http://server:9000", "AUTHENTIK_HOST_BROWSER": "https://auth.example.test",
            "AUTHENTIK_INSECURE": "true", "AUTHENTIK_TOKEN": config["outpost_token"],
        }, memory="384m", shm_size="256m")
        hosts = ["auth.example.test"] + [resolve_url(entry["attrs"]["external_host"], "example.test").removeprefix("https://")
            for entry in load_blueprint(BLUEPRINT.read_text())["entries"]
            if entry["model"] == "authentik_providers_proxy.proxyprovider"]
        config["callback_hosts"] = hosts
        routing = yaml.safe_load((HERE / "traefik.yml").read_text())
        compose = yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())
        labels = dict(label.split("=", 1) for label in compose["services"]["proxy"]["deploy"]["labels"])
        for name in ("authentik-outpost-callback", "authentik-outpost"):
            prefix = f"traefik.http.routers.{name}"
            assert labels[prefix + ".service"] == "authentik-outpost"
            assert prefix + ".middlewares" not in labels
            routing["http"]["routers"][name] = {
                "rule": labels[prefix + ".rule"].replace("${BASE_DOMAIN}", "example.test"),
                "priority": int(labels[prefix + ".priority"]), "service": "outpost", "tls": {},
            }
        traefik = start("traefik", "traefik:v3.6.1", memory="128m", aliases=hosts, command=[
            "--entrypoints.websecure.address=:443", "--providers.file.filename=/tmp/dynamic.yaml",
            "--log.level=WARN", "--accesslog=false",
        ])
        cert, key = tls_certificate
        copy_files(traefik, {"/tmp/dynamic.yaml": yaml.safe_dump(routing),
                             "/tmp/test.crt": cert, "/tmp/test.key": key})
        # Restart because Traefik may have started before its file provider config existed.
        traefik.restart(timeout=5)
        copy_files(browser, {"/tmp/client-config.json": json.dumps(config), "/tmp/test.crt": cert,
                             "/tmp/authentication_checks.py": (HERE / "authentication_checks.py").read_bytes()})
        execute(worker, ["mkdir", "-p", "/blueprints/homelab"], redactions, user="0")
        execute(worker, ["chown", "1000:1000", "/blueprints/homelab"], redactions, user="0")
        execute(worker, ["mkdir", "-p", "/tmp/blueprints"], redactions)
        copy_files(worker, {"/tmp/blueprints/forward-auth-applications.yaml": BLUEPRINT.read_bytes(),
                            "/tmp/copy-blueprints.sh": (APP_ROOT / "copy-blueprints.sh").read_bytes()})
        yield {"server": server, "worker": worker, "outpost": outpost, "browser": browser}


@pytest.fixture
def authentik_command(authentik_stack, redactions):
    def run(command):
        __tracebackhide__ = True
        run_authentik_command(authentik_stack["server"], command, redactions)
    return run


@pytest.fixture
def authentication_check(authentik_stack, redactions):
    def run(check):
        __tracebackhide__ = True
        execute(authentik_stack["browser"], ["python", "/tmp/authentication_checks.py", check], redactions)
    return run
