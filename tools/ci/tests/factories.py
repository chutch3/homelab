from polyfactory.factories import DataclassFactory

from ci.models import Suite, TestProject


class TestProjectFactory(DataclassFactory[TestProject]):
    __test__ = False  # not a pytest test class, despite the name


class SuiteFactory(DataclassFactory[Suite]):
    compose = None
