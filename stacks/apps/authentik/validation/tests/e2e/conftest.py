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

from blueprint_yaml import load_blueprint, resolve_url


HERE = Path(__file__).resolve().parent
ENVIRONMENT = HERE / "environment"
APP_ROOT = HERE.parents[2]
BLUEPRINT = APP_ROOT / "blueprints/forward-auth-applications.yaml"
RESOURCE_LABEL = "io.homelab.authentik-test"
SERVER_IMAGE = "authentik/server:2026.5.2@sha256:3ddf09bbf69ded6a9634ecd753a01608d477f811e99bb5ffe9fc2ef7ad1c6581"
OUTPOST_IMAGE = "authentik/proxy:2026.5.2@sha256:954fbd562282b46b6c646b0e50bf069d7e31c1139098e44f92eb7d63336c07f8"
TRAEFIK_IMAGE = "traefik:v3.6.1"


@pytest.fixture(scope="module")
def docker_network():
    check_image_versions()
    endpoint = os.environ.get("AUTHENTIK_TEST_DOCKER_HOST") or "unix:///var/run/docker.sock"
    # Testcontainers' resource reaper also reads DOCKER_HOST during construction.
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("DOCKER_HOST", endpoint)
        environment.delenv("DOCKER_CONTEXT", raising=False)
        with Network(docker_network_kw={"internal": True, "labels": {RESOURCE_LABEL: "true"}}) as network:
            yield network


@pytest.fixture(scope="module")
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


@pytest.fixture(scope="module")
def redactions():
    return []


@pytest.fixture(scope="module")
def container_factory(docker_network):
    run_id = uuid4().hex[:12]

    def create(role, image, *, memory="256m", aliases=(), **kwargs):
        return DockerContainer(
            image, network=docker_network, network_aliases=[role, *aliases],
            name=f"ak-test-{run_id}-{role}",
            labels={RESOURCE_LABEL: "true", "traefik.enable": "false"},
            mem_limit=memory, nano_cpus=1_000_000_000, **kwargs,
        )

    return create


@pytest.fixture(scope="module")
def database(container_factory, authentik_environment):
    with container_factory("database", "postgres:16-alpine", memory="512m", env={
        "POSTGRES_USER": "authentik", "POSTGRES_PASSWORD": authentik_environment["AUTHENTIK_POSTGRESQL__PASSWORD"],
        "POSTGRES_DB": "authentik_test",
    }) as container:
        yield container.get_wrapped_container()


@pytest.fixture(scope="module")
def redis(container_factory):
    with container_factory("redis", "redis:7-alpine", memory="128m",
                           command="redis-server --save '' --appendonly no") as container:
        yield container.get_wrapped_container()


@pytest.fixture(scope="module")
def authentik_environment(redactions):
    env = {
        "AUTHENTIK_TEST": "disposable", "TEST_PASSWORD": secrets.token_urlsafe(32),
        "AUTHENTIK_POSTGRESQL__HOST": "database", "AUTHENTIK_POSTGRESQL__NAME": "authentik_test",
        "AUTHENTIK_POSTGRESQL__USER": "authentik",
        "AUTHENTIK_POSTGRESQL__PASSWORD": secrets.token_urlsafe(32),
        "AUTHENTIK_REDIS__HOST": "redis", "AUTHENTIK_SECRET_KEY": secrets.token_urlsafe(48),
        "AUTHENTIK_ERROR_REPORTING__ENABLED": "false", "AUTHENTIK_LOG_LEVEL": "warning",
        "AUTHENTIK_DISABLE_UPDATE_CHECK": "true", "BASE_DOMAIN": "example.test",
    }
    redactions.extend([env["TEST_PASSWORD"], env["AUTHENTIK_POSTGRESQL__PASSWORD"], env["AUTHENTIK_SECRET_KEY"]])
    return env


@pytest.fixture(scope="module")
def authentik_worker(container_factory, database, redis, authentik_environment, redactions):
    with container_factory("worker", SERVER_IMAGE, command="worker",
                           env=authentik_environment, memory="1536m") as container:
        worker = container.get_wrapped_container()
        execute(worker, ["mkdir", "-p", "/blueprints/homelab"], redactions, user="0")
        execute(worker, ["chown", "1000:1000", "/blueprints/homelab"], redactions, user="0")
        execute(worker, ["mkdir", "-p", "/tmp/blueprints"], redactions)
        copy_files(worker, {"/tmp/blueprints/forward-auth-applications.yaml": BLUEPRINT.read_bytes(),
                            "/tmp/copy-blueprints.sh": (APP_ROOT / "copy-blueprints.sh").read_bytes()})
        yield worker


@pytest.fixture(scope="module")
def authentik_server(container_factory, authentik_worker, authentik_environment):
    with container_factory("server", SERVER_IMAGE, command="server",
                           env=authentik_environment, memory="1536m") as container:
        server = container.get_wrapped_container()
        deadline = time.monotonic() + 300
        while True:
            server.reload()
            if server.attrs["State"].get("Health", {}).get("Status") == "healthy":
                break
            if not server.attrs["State"]["Running"] or time.monotonic() >= deadline:
                pytest.fail("Temporary Authentik server did not become healthy", pytrace=False)
            time.sleep(3)
        yield server


@pytest.fixture(scope="module")
def seeded_authentik(authentik_server, authentik_environment, redactions):
    copy_files(authentik_server, {
        "/tmp/authentik_setup.py": (ENVIRONMENT / "authentik_setup.py").read_bytes(),
        "/tmp/native-blueprint.yaml": BLUEPRINT.read_bytes(),
    })
    config = read_result(authentik_server, "authentik_setup.seed", redactions, command=("ak", "shell"))
    config["client"]["human_password"] = authentik_environment["TEST_PASSWORD"]
    redactions.extend([config["outpost_token"], config["client"]["password"]])
    return config


@pytest.fixture
def missing_application_validation(seeded_authentik, authentik_server, redactions):
    return read_result(authentik_server, "authentik_setup.validate_missing_application",
                       redactions, command=("ak", "shell"))


@pytest.fixture(scope="module")
def outpost(container_factory, seeded_authentik):
    with container_factory("outpost", OUTPOST_IMAGE, memory="384m", shm_size="256m", env={
        "AUTHENTIK_HOST": "http://server:9000", "AUTHENTIK_HOST_BROWSER": "https://auth.example.test",
        "AUTHENTIK_INSECURE": "true", "AUTHENTIK_TOKEN": seeded_authentik["outpost_token"],
    }) as container:
        yield container.get_wrapped_container()


@pytest.fixture(scope="module")
def backend(container_factory):
    with container_factory("backend", "python:3.12-alpine", memory="64m",
                           command=["python", "-m", "http.server", "8080", "--directory", "/tmp"]) as container:
        backend = container.get_wrapped_container()
        copy_files(backend, {"/tmp/index.html": "authenticated-test-backend",
                             "/tmp/dashboard-data": "authenticated-test-backend"})
        yield backend


@pytest.fixture(scope="module")
def application_urls():
    return {
        entry["identifiers"]["slug"]: resolve_url(entry["attrs"]["meta_launch_url"], "example.test")
        for entry in load_blueprint(BLUEPRINT.read_text())["entries"]
        if entry["model"] == "authentik_core.application" and "provider" in entry["attrs"]
    }


@pytest.fixture(scope="module")
def callback_hosts(application_urls):
    return ["auth.example.test", *(url.removeprefix("https://") for url in application_urls.values())]


@pytest.fixture(scope="module")
def traefik(container_factory, outpost, backend, callback_hosts, tls_certificate):
    with container_factory("traefik", TRAEFIK_IMAGE, memory="128m", aliases=callback_hosts, command=[
        "--entrypoints.websecure.address=:443", "--providers.file.filename=/tmp/dynamic.yaml",
        "--log.level=WARN", "--accesslog=false",
    ]) as container:
        traefik = container.get_wrapped_container()
        cert, key = tls_certificate
        copy_files(traefik, {"/tmp/dynamic.yaml": yaml.safe_dump(traefik_config()),
                             "/tmp/test.crt": cert, "/tmp/test.key": key})
        # Restart because Traefik may have started before its file provider config existed.
        traefik.restart(timeout=5)
        yield traefik


@pytest.fixture(scope="module")
def browser(container_factory, traefik, seeded_authentik, callback_hosts, tls_certificate):
    with DockerImage(path=str(ENVIRONMENT), tag=f"ak-test-browser:{uuid4().hex[:12]}", clean_up=True) as image:
        with container_factory("browser", str(image), memory="1536m", shm_size="256m") as container:
            browser = container.get_wrapped_container()
            config = {**seeded_authentik["client"], "callback_hosts": callback_hosts}
            copy_files(browser, {
                "/tmp/client-config.json": json.dumps(config),
                "/tmp/test.crt": tls_certificate[0],
            })
            yield browser


@pytest.fixture(scope="module")
def baseline(browser, redactions):
    return read_result(browser, "client.baseline", redactions)


@pytest.fixture(scope="module")
def migration(baseline, authentik_worker, authentik_server, seeded_authentik, outpost, redactions):
    execute(authentik_worker, [
        "bash", "/tmp/copy-blueprints.sh", "--apply", "--destination", "/blueprints/homelab",
    ], redactions)
    result = read_result(authentik_server, "authentik_setup.migrate", redactions, command=("ak", "shell"))
    outpost.restart(timeout=5)
    return {"before": seeded_authentik["before"], "existing": seeded_authentik["existing"], **result}


@pytest.fixture(scope="module")
def client(migration, browser, redactions):
    def read(probe):
        return read_result(browser, f"client.{probe}", redactions)

    read("wait_for_outpost")
    return read


def check_image_versions():
    authentik = yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())["services"]
    proxy = yaml.safe_load((APP_ROOT.parents[1] / "reverse-proxy/docker-compose.yml").read_text())["services"]
    assert image_tag(SERVER_IMAGE) == image_tag(authentik["server"]["image"])
    assert image_tag(SERVER_IMAGE) == image_tag(authentik["worker"]["image"])
    assert image_tag(OUTPOST_IMAGE) == image_tag(authentik["proxy"]["image"])
    assert image_tag(TRAEFIK_IMAGE) == image_tag(proxy["traefik"]["image"])


def image_tag(image):
    return image.partition("@")[0].rsplit(":", 1)[1]


def traefik_config():
    routing = yaml.safe_load((ENVIRONMENT / "traefik.yml").read_text())
    compose = yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())
    labels = dict(label.split("=", 1) for label in compose["services"]["proxy"]["deploy"]["labels"])
    for name in ("authentik-outpost-callback", "authentik-outpost"):
        prefix = f"traefik.http.routers.{name}"
        routing["http"]["routers"][name] = {
            "rule": labels[prefix + ".rule"].replace("${BASE_DOMAIN}", "example.test").replace("$$", "$"),
            "priority": int(labels[prefix + ".priority"]), "service": "outpost", "tls": {},
        }
    return routing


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


def execute(container, argv, redactions, *, user=None):
    __tracebackhide__ = True
    result = container.exec_run(argv, user=user)
    text = re.sub(r"\x1b\[[0-9;]*m", "", result.output.decode(errors="replace"))
    if result.exit_code:
        # Bootstrap logs can contain credentials and OAuth callback URLs.
        safe_lines = [line.strip() for line in text.splitlines()
                      if re.match(r'\s*File "/tmp/.*\.py", line \d+|^(?:[\w]+\.)*\w*(?:Error|Exception)\b', line)]
        message = re.sub(r"https?://\S+", "[URL omitted]", " ".join(safe_lines))
        for secret in redactions:
            message = message.replace(secret, "[redacted]")
        pytest.fail(f"{argv[0]} failed ({result.exit_code}): {message}", pytrace=False)
    return text


def read_result(container, operation, redactions, *, command=("python",)):
    __tracebackhide__ = True
    module = operation.partition(".")[0]
    script = (
        "import sys, json; sys.path.insert(0, '/tmp'); "
        f"import {module}; print('RESULT=' + json.dumps({operation}()))"
    )
    output = execute(container, [*command, "-c", script], redactions)
    for line in output.splitlines():
        if line.startswith("RESULT="):
            return json.loads(line.removeprefix("RESULT="))
    pytest.fail(f"No result for {operation}", pytrace=False)
