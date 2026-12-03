"""Test suite for unused class attributes."""
import ast
import functools
import importlib.util
from pathlib import Path
import re

import pytest

import sacamantecas

# Pairs of function name and constant stem.
# The stem is allowed to be used within the function, no matter if it is
# not used to build the corresponding exception.
ALLOWED_ERROR_MESSAGE_USES = {
    ('retrieval_error_message', 'SKIMMING'),  # The function does not build the exception, its caller does.
}


class ErrorMessageAuditor(ast.NodeVisitor):
    """Audit that error message constants are used properly.

    `Messages.<STEM>_ERROR_*` constants should only be used for building
    `<Stem>Error` exceptions.

    A usage is valid when the constant, or the string from of a call to
    its `format()` method, is an argument of the exception building call
    or when it is stored in a local variable which is then passed to the
    building call in the same function.

    Anything else must be allowed explicitly.
    """

    CONSTANT_NAME_PATTERN = re.compile(r'^(?P<stem>[A-Z]+)_ERROR_')

    def __init__(self, allowed: set[tuple[str, str]]) -> None:
        """Initialize with the *allowed* usage pairs."""
        self.allowed = allowed
        self.stale_allowed = set(allowed)
        self.violations: list[tuple[int, str]] = []
        self.ancestors: list[ast.AST] = []

    def visit(self, node: ast.AST) -> None:
        """Visit *node*, keeping track of its ancestors."""
        self.ancestors.append(node)
        super().visit(node)
        self.ancestors.pop()

    def visit_Attribute(self, node: ast.Attribute) -> None:  # pylint: disable=invalid-name
        """Audit `Messages.<STEM>_ERROR_*` usages."""
        if (
            isinstance(node.value, ast.Name)
            and node.value.id == sacamantecas.Messages.__name__
            and (match := self.CONSTANT_NAME_PATTERN.match(node.attr))
        ):
            self.audit_usage(node, match['stem'])
        self.generic_visit(node)

    @staticmethod
    def is_passed_to_exception_call(function: ast.AST, variable: str, class_name: str) -> bool:
        """Check if *variable* is an argument of a *class_name* call.

        Search *function* for a call whose name matches *class_name* in
        a case-insensitive manner and has *variable* as a positional or
        keyword argument.

        This checks call arguments, not whether the exception is raised
        or appears in execution order.

        Return `False` if *function* is `None` or no match is found.
        """
        for node in ast.walk(function):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id.lower() == class_name
            ):
                arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
                if any(isinstance(argument, ast.Name) and argument.id == variable for argument in arguments):
                    return True
        return False

    def audit_usage(self, usage: ast.Attribute, stem: str) -> None:
        """Audit a single *usage* of a constant.

        The constant name starts with *stem*.
        """
        class_name = f'{stem.lower()}error'

        enclosing_function = None
        for ancestor in reversed(self.ancestors):
            if isinstance(ancestor, ast.FunctionDef | ast.AsyncFunctionDef):
                enclosing_function = ancestor
                break
        allowed_key = (enclosing_function.name if enclosing_function else '', stem)

        expression: ast.expr = usage
        parents = self.ancestors[-2::-1]
        if (
            len(parents) > 1
            and isinstance(parents[0], ast.Attribute)
            and parents[0].attr == 'format'
            and isinstance(parents[1], ast.Call)
            and parents[1].func is parents[0]
        ):
            expression = parents[1]
            parents = parents[2:]
        consumer = parents[0]

        if isinstance(consumer, ast.Call) and isinstance(consumer.func, ast.Name):
            arguments = [*consumer.args, *(keyword.value for keyword in consumer.keywords)]
            if (
                any(argument is expression for argument in arguments)
                and consumer.func.id.lower() == class_name
            ):
                return
        elif (
            isinstance(consumer, ast.Assign)
            and len(consumer.targets) == 1
            and isinstance(consumer.targets[0], ast.Name)
            and enclosing_function is not None
            and self.is_passed_to_exception_call(enclosing_function, consumer.targets[0].id, class_name)
        ):
            return
        if allowed_key in self.allowed:
            self.stale_allowed.discard(allowed_key)
            return
        self.violations.append((usage.lineno, usage.attr))


# pylint: disable-next=unused-variable
def test_error_messages_usage_pairing() -> None:
    """Test `Messages.<STEM>_ERROR_*` constants usage is paired.

    Constants named like `Messages.<STEM>_ERROR_*` should *only* be used
    to build exceptions named like `<Stem>Error`, that is, they have to
    to be properly 'paired'.
    """
    auditor = ErrorMessageAuditor(ALLOWED_ERROR_MESSAGE_USES)
    for codetree in codetrees():
        auditor.visit(codetree)

    assert not auditor.violations
    assert not auditor.stale_allowed


class UsageTrackerAuditor(ast.NodeVisitor):
    """Simple auditor for checking if all class attributes are used.

    The audited class must only hold constants, one per line.

    Nested classes, methods and assignments to anything but a plain name
    are reported in `violations` as pairs of line number and reason, and
    their contents are not tracked.
    """

    # Reasons reported by for code that breaks the design of the audited
    # classes: constants only, one per line.
    NESTED_CLASS_VIOLATION = 'nested_class'
    METHOD_VIOLATION = 'method'
    NON_NAME_TARGET_VIOLATION = 'non_name_target'

    def __init__(self, class_name: str) -> None:
        """Initialize visitor with class name."""
        self.class_name = class_name
        self.within_classdef = False
        self.within_attributedef = False
        self.unused_attributes: set[str] = set()
        self.violations: list[tuple[int, str]] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # pylint: disable=invalid-name
        """Mark class definition for further processing."""
        if self.within_classdef:
            self.violations.append((node.lineno, self.NESTED_CLASS_VIOLATION))
            return
        if node.name == self.class_name:
            self.within_classdef = True
        self.generic_visit(node)
        self.within_classdef = False

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # pylint: disable=invalid-name
        """Audit function definitions."""
        self.audit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # pylint: disable=invalid-name
        """Audit asynchronous function definitions."""
        self.audit_function(node)

    def audit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Report *node* if it is a method of the audited class."""
        if self.within_classdef:
            self.violations.append((node.lineno, self.METHOD_VIOLATION))
            return
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:  # pylint: disable=invalid-name
        """Mark class attributes for further processing."""
        if not self.within_classdef:
            self.generic_visit(node)
            return
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.unused_attributes.add(target.id)
            else:
                self.violations.append((node.lineno, self.NON_NAME_TARGET_VIOLATION))
        self.within_attributedef = True
        self.visit(node.value)
        self.within_attributedef = False

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:  # pylint: disable=invalid-name
        """Mark annotated class attributes for further processing."""
        if not self.within_classdef or node.value is None:
            self.generic_visit(node)
            return
        if isinstance(node.target, ast.Name):
            self.unused_attributes.add(node.target.id)
        else:
            self.violations.append((node.lineno, self.NON_NAME_TARGET_VIOLATION))
        self.within_attributedef = True
        self.visit(node.value)
        self.within_attributedef = False

    def visit_Name(self, node: ast.Name) -> None:  # pylint: disable=invalid-name
        """Find attribute usage within class definition itself."""
        if not self.within_classdef or not self.within_attributedef or \
            not node.id.isupper() or node.id.startswith('__'):
            self.generic_visit(node)
            return
        self.unused_attributes.discard(node.id)

    def visit_Attribute(self, node: ast.Attribute) -> None:  # pylint: disable=invalid-name
        """Find attribute usage."""
        if not isinstance(node.value, ast.Name) or node.value.id != self.class_name:
            self.generic_visit(node)
            return
        self.unused_attributes.discard(node.attr)


@functools.cache
def codetrees() -> list[ast.Module]:
    """Get the parsed code trees of the package."""
    package_name = sacamantecas.__package__
    assert package_name is not None
    package_entry_point_name = f'{package_name}.__main__'

    trees: list[ast.Module] = []
    for name in package_name, package_entry_point_name:
        spec = importlib.util.find_spec(name)
        assert spec is not None
        assert spec.origin is not None
        trees.append(ast.parse(Path(spec.origin).read_text(encoding='utf-8')))

    return trees


@pytest.mark.parametrize('classname', [
    pytest.param(sacamantecas.ExitCodes.__name__, id='exitcodes'),
    pytest.param(sacamantecas.Messages.__name__, id='messages'),
    pytest.param(sacamantecas.Debug.__name__, id='debug_messages'),
    pytest.param(sacamantecas.Paths.__name__, id='paths'),
])
# pylint: disable-next=unused-variable
def test_no_unused_class_attributes(classname: str) -> None:
    """Test that all attributes in classname are used."""
    auditor = UsageTrackerAuditor(classname)
    for codetree in codetrees():
        auditor.visit(codetree)

    assert not auditor.violations
    assert auditor.unused_attributes == set()


########################################################################
#
# The following tests exercise the auditors themselves.
#
########################################################################


@pytest.mark.parametrize(('source', 'allowed', 'expected'), [
    pytest.param(
        (
            'raise GatewayError(Messages.GATEWAY_ERROR_SAMPLE)'
        ),
        set[tuple[str, str]](),
        [],
        id='direct',
    ),
    pytest.param(
        (
            'raise IniFileError(Messages.INIFILE_ERROR_SAMPLE.format(path))'
        ),
        set[tuple[str, str]](),
        [],
        id='formatted',
    ),
    pytest.param(
        (
            'def f():\n'
            '    message = Messages.PROFILE_ERROR_SAMPLE.format(path)\n'
            '    raise ProfileError(message)'
        ),
        set[tuple[str, str]](),
        [],
        id='through_variable',
    ),
    pytest.param(
        (
            'raise ProfileError(Messages.INIFILE_ERROR_SAMPLE)'
        ),
        set[tuple[str, str]](),
        [(1, 'INIFILE_ERROR_SAMPLE')],
        id='wrong_class',
    ),
    pytest.param(
        (
            'warning(Messages.GATEWAY_ERROR_SAMPLE)'
        ),
        set[tuple[str, str]](),
        [(1, 'GATEWAY_ERROR_SAMPLE')],
        id='outside_exception',
    ),
    pytest.param(
        (
            'logger.error(Messages.GATEWAY_ERROR_SAMPLE)'
        ),
        set[tuple[str, str]](),
        [(1, 'GATEWAY_ERROR_SAMPLE')],
        id='method_call',
    ),
    pytest.param(
        (
            'def f():\n'
            '    return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        set[tuple[str, str]](),
        [(2, 'SKIMMING_ERROR_SAMPLE')],
        id='returned',
    ),
    pytest.param(
        (
            'def f():\n'
            '    message = Messages.GATEWAY_ERROR_SAMPLE\n'
            '    return message'
        ),
        set[tuple[str, str]](),
        [(2, 'GATEWAY_ERROR_SAMPLE')],
        id='variable_not_raised',
    ),
    pytest.param(
        (
            'def f():\n'
            '    message = Messages.GATEWAY_ERROR_SAMPLE\n'
            '    raise ProfileError(message)'
        ),
        set[tuple[str, str]](),
        [(2, 'GATEWAY_ERROR_SAMPLE')],
        id='variable_wrong_class',
    ),
    pytest.param(
        (
            'def f():\n'
            '    message = Messages.GATEWAY_ERROR_SAMPLE\n'
            '    raise GatewayError(other)'
        ),
        set[tuple[str, str]](),
        [(2, 'GATEWAY_ERROR_SAMPLE')],
        id='variable_other_name',
    ),
    pytest.param(
        (
            'message = Messages.GATEWAY_ERROR_SAMPLE\n'
            'raise GatewayError(message)'
        ),
        set[tuple[str, str]](),
        [(1, 'GATEWAY_ERROR_SAMPLE')],
        id='module_level_variable',
    ),
    pytest.param(
        (
            'error(Messages.ERROR_SAMPLE)'
        ),
        set[tuple[str, str]](),
        [],
        id='no_stem',
    ),
    pytest.param(
        (
            'x = Messages.URL_ACCESS_REASON_HTTP_ERROR'
        ),
        set[tuple[str, str]](),
        [],
        id='other_prefix',
    ),
    pytest.param(
        (
            'raise GatewayError(Other.GATEWAY_ERROR_SAMPLE)'
        ),
        set[tuple[str, str]](),
        [],
        id='other_class_name',
    ),
    pytest.param(
        (
            'def helper():\n'
            '    return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        {('helper', 'SKIMMING')},
        [],
        id='allowed',
    ),
    pytest.param(
        (
            'def other():\n'
            '    return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        {('helper', 'SKIMMING')},
        [(2, 'SKIMMING_ERROR_SAMPLE')],
        id='allowed_other_function',
    ),
    pytest.param(
        (
            'def helper():\n'
            '    return Messages.GATEWAY_ERROR_SAMPLE'
        ),
        {('helper', 'SKIMMING')},
        [(2, 'GATEWAY_ERROR_SAMPLE')],
        id='allowed_other_stem',
    ),
    pytest.param(
        (
            'def outer():\n'
            '    def inner():\n'
            '        return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        {('inner', 'SKIMMING')},
        [],
        id='allowed_nested_function',
    ),
])
# pylint: disable-next=unused-variable
def test_error_message_auditor(source: str, allowed: set[tuple[str, str]], expected: list[tuple[int, str]]) -> None:
    """Test that `ErrorMessageAuditor` reports properly."""
    auditor = ErrorMessageAuditor(allowed)

    auditor.visit(ast.parse(source))

    assert auditor.violations == expected


@pytest.mark.parametrize(('source', 'allowed', 'expected'), [
    pytest.param(
        (
            'def helper():\n'
            '    return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        {('helper', 'SKIMMING')},
        set[tuple[str, str]](),
        id='allowed_entry_consumed',
    ),
    pytest.param(
        (
            'def outer():\n'
            '    def inner():\n'
            '        return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        {('inner', 'SKIMMING')},
        set[tuple[str, str]](),
        id='allowed_entry_consumed_nested_function',
    ),
    pytest.param(
        (
            'def other():\n'
            '    return Messages.SKIMMING_ERROR_SAMPLE'
        ),
        {('helper', 'SKIMMING')},
        {('helper', 'SKIMMING')},
        id='allowed_entry_other_function_stays_stale',
    ),
    pytest.param(
        (
            'def helper():\n'
            '    return Messages.GATEWAY_ERROR_SAMPLE'
        ),
        {('helper', 'SKIMMING')},
        {('helper', 'SKIMMING')},
        id='allowed_entry_other_stem_stays_stale',
    ),
    pytest.param(
        (
            'def helper():\n'
            '    pass'
        ),
        {('helper', 'SKIMMING')},
        {('helper', 'SKIMMING')},
        id='allowed_entry_unused_stays_stale',
    ),
])
# pylint: disable-next=unused-variable
def test_error_message_auditor_stale_allowed(
    source: str,
    allowed: set[tuple[str, str]],
    expected: set[tuple[str, str]],
) -> None:
    """Test `ErrorMessageAuditor.stale_allowed` proper handling.

    It should consume only the allowed pairs actually used.
    """
    auditor = ErrorMessageAuditor(allowed)

    auditor.visit(ast.parse(source))

    assert auditor.stale_allowed == expected


@pytest.mark.parametrize(('source', 'class_name', 'expected'), [
    pytest.param(
        (
            'class Config:\n'
            '    USED = 1\n'
            '\n'
            'x = Config.USED'
        ),
        'Config',
        set[str](),
        id='used_via_attribute',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    UNUSED = 1\n'
            '\n'
            'x = 1'
        ),
        'Config',
        {'UNUSED'},
        id='unused_attribute',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    BASE = 1\n'
            '    DERIVED = BASE + 1\n'
            '\n'
            'x = Config.DERIVED'
        ),
        'Config',
        set[str](),
        id='used_within_class_definition',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    BASE = 1\n'
            '    DERIVED = BASE\n'
            '\n'
            'x = Config.DERIVED'
        ),
        'Config',
        set[str](),
        id='used_within_class_definition_bare_name',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    ANNOTATED: int = 1\n'
            '\n'
            'x = Config.ANNOTATED'
        ),
        'Config',
        set[str](),
        id='annotated_used',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    ANNOTATED: int = 1\n'
            '\n'
            'x = 1'
        ),
        'Config',
        {'ANNOTATED'},
        id='annotated_unused',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    NO_VALUE: int\n'
            '\n'
            'x = 1'
        ),
        'Config',
        set[str](),
        id='annotated_without_value_ignored',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    USED = 1\n'
            '\n'
            'x = Other.USED'
        ),
        'Config',
        {'USED'},
        id='other_class_attribute_ignored',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    USED = 1\n'
            '\n'
            'class Other:\n'
            '    USED = 2\n'
            '\n'
            'x = Other.USED'
        ),
        'Config',
        {'USED'},
        id='same_attribute_on_other_class_ignored',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    lower = 1\n'
            '    DERIVED = lower + 1\n'
            '\n'
            'x = Config.DERIVED'
        ),
        'Config',
        {'lower'},
        id='lowercase_in_class_body_not_marked_used',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    __DUNDER__ = 1\n'
            '    DERIVED = __DUNDER__ + 1\n'
            '\n'
            'x = Config.DERIVED'
        ),
        'Config',
        {'__DUNDER__'},
        id='dunder_in_class_body_not_marked_used',
    ),
    pytest.param(
        (
            'class Other:\n'
            '    def method(self):\n'
            '        local = 1\n'
            '\n'
            'class Config:\n'
            '    USED = 1\n'
            '\n'
            'x = Config.USED'
        ),
        'Config',
        set[str](),
        id='method_of_other_class_ignored',
    ),
])
# pylint: disable-next=unused-variable
def test_usage_tracker_auditor(source: str, class_name: str, expected: set[str]) -> None:
    """Test that `UsageTrackerAuditor` tracks attributes properly."""
    auditor = UsageTrackerAuditor(class_name)

    auditor.visit(ast.parse(source))

    assert not auditor.violations
    assert auditor.unused_attributes == expected


@pytest.mark.parametrize(('source', 'expected_violations', 'expected_unused'), [
    pytest.param(
        (
            'class Config:\n'
            '    USED = 1\n'
            '\n'
            '    def method(self):\n'
            '        local = 1\n'
            '        return local\n'
            '\n'
            'x = Config.USED'
        ),
        [(4, UsageTrackerAuditor.METHOD_VIOLATION)],
        set[str](),
        id='method',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    async def method(self):\n'
            '        pass'
        ),
        [(2, UsageTrackerAuditor.METHOD_VIOLATION)],
        set[str](),
        id='async_method',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    class Inner:\n'
            '        INNER = 1\n'
            '\n'
            '    UNUSED = 1'
        ),
        [(2, UsageTrackerAuditor.NESTED_CLASS_VIOLATION)],
        {'UNUSED'},
        id='nested_class_contents_ignored_and_tracking_continues',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    FIRST, SECOND = 1, 2'
        ),
        [(2, UsageTrackerAuditor.NON_NAME_TARGET_VIOLATION)],
        set[str](),
        id='tuple_target',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    obj.attribute = 1'
        ),
        [(2, UsageTrackerAuditor.NON_NAME_TARGET_VIOLATION)],
        set[str](),
        id='attribute_target',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    obj.attribute: int = 1'
        ),
        [(2, UsageTrackerAuditor.NON_NAME_TARGET_VIOLATION)],
        set[str](),
        id='annotated_attribute_target',
    ),
    pytest.param(
        (
            'class Config:\n'
            '    FIRST, SECOND = 1, 2\n'
            '\n'
            '    def method(self):\n'
            '        pass'
        ),
        [(2, UsageTrackerAuditor.NON_NAME_TARGET_VIOLATION), (4, UsageTrackerAuditor.METHOD_VIOLATION)],
        set[str](),
        id='several_violations_collected',
    ),
])
# pylint: disable-next=unused-variable
def test_usage_tracker_auditor_violations(
    source: str,
    expected_violations: list[tuple[int, str]],
    expected_unused: set[str],
) -> None:
    """Test that `UsageTrackerAuditor` reports violations properly."""
    auditor = UsageTrackerAuditor('Config')

    auditor.visit(ast.parse(source))

    assert auditor.violations == expected_violations
    assert auditor.unused_attributes == expected_unused
