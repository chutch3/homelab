from __future__ import annotations

from dependency_injector import containers, providers
from fsspec.implementations.local import LocalFileSystem

from ci.adapters import Subprocess, SystemClock
from ci.apptests import SuiteRunner
from ci.catalog import BuildFactory, ServiceFactory, StackCatalog, StackFactory
from ci.deploy import DeployPlanner
from ci.docker import Docker
from ci.gc import RegistryGc
from ci.git import Git
from ci.stackcheck import load_ratchet
from ci.testing.inventory import Inventory
from ci.testing.language import (
    AnsibleLanguage,
    BashLanguage,
    JsLanguage,
    PythonLanguage,
)


class Container(containers.DeclarativeContainer):
    config = providers.Configuration()

    filesystem = providers.Singleton(LocalFileSystem)
    commands = providers.Singleton(Subprocess)
    clock = providers.Singleton(SystemClock)

    git = providers.Singleton(Git, repo_root=config.repo_root)
    build_factory = providers.Singleton(BuildFactory)
    service_factory = providers.Singleton(ServiceFactory, builds=build_factory)
    stack_factory = providers.Singleton(
        StackFactory, services=service_factory, repo_root=config.repo_root
    )
    stack_catalog = providers.Singleton(
        StackCatalog,
        filesystem=filesystem,
        git=git,
        stacks=stack_factory,
        repo_root=config.repo_root,
    )

    python_language = providers.Factory(PythonLanguage, filesystem=filesystem)
    js_language = providers.Factory(JsLanguage, filesystem=filesystem)
    ansible_language = providers.Factory(AnsibleLanguage, filesystem=filesystem)
    bash_language = providers.Factory(BashLanguage, filesystem=filesystem)

    languages = providers.List(
        python_language, js_language, ansible_language, bash_language
    )

    inventory = providers.Singleton(
        Inventory, git=git, languages=languages, repo_root=config.repo_root
    )

    suite_runner = providers.Factory(
        SuiteRunner,
        git=git,
        inventory=inventory,
        languages=languages,
        repo_root=config.repo_root,
    )
    registry_gc = providers.Factory(
        RegistryGc, catalog=stack_catalog, commands=commands, clock=clock
    )

    ratchet = providers.Factory(
        load_ratchet, filesystem=filesystem, repo_root=config.repo_root
    )
    docker = providers.Singleton(Docker, commands=commands)
    planner = providers.Factory(DeployPlanner, catalog=stack_catalog, docker=docker)
