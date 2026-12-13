from polyfactory.factories import DataclassFactory

from ci.models import Project, Suite


class ProjectFactory(DataclassFactory[Project]): ...


class SuiteFactory(DataclassFactory[Suite]):
    compose = None
