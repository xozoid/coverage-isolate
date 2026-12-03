import pytest
import subject

@pytest.fixture(scope="session")
def session_fixture():
    subject.setup()
    yield
    subject.teardown()

@pytest.fixture
def fixture(session_fixture, module_fixture):
    subject.setup()
    yield
    subject.teardown()

@pytest.fixture(scope="module")
def module_fixture():
    subject.module_setup()
    yield
    subject.module_teardown()

def test_first(fixture):
    subject.call()
    subject.shared()

def test_second(fixture):
    subject.shared()
