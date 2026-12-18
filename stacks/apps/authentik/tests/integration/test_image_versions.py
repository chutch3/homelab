import pytest

from e2e.environment.images import OUTPOST_IMAGE, SERVER_IMAGE, TRAEFIK_IMAGE


@pytest.mark.parametrize(
    "service, image",
    [("server", SERVER_IMAGE), ("worker", SERVER_IMAGE), ("proxy", OUTPOST_IMAGE)],
    ids=["server", "worker", "proxy"],
)
def test_authentik_image_version(authentik_compose, service, image):
    deployed = authentik_compose["services"][service]["image"]
    assert image_tag(image) == image_tag(deployed)


def test_traefik_image_version(traefik_compose):
    deployed = traefik_compose["services"]["traefik"]["image"]
    assert image_tag(TRAEFIK_IMAGE) == image_tag(deployed)


def image_tag(image):
    return image.partition("@")[0].rsplit(":", 1)[1]
