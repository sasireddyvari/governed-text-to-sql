from unittest.mock import Mock

import pytest

from examples.benchmark import seed
from governed_sql import Policy, QueryRejected, ReadOnlyExecutor, Service


@pytest.fixture
def executor(tmp_path):
    path = tmp_path / 'data.db'
    seed(path)
    return ReadOnlyExecutor(path, Policy({'sales': frozenset({'region', 'amount'})}, max_rows=1))


def test_schema(executor):
    assert executor.schema() == {'sales': ['amount', 'region']}


def test_deterministic(executor):
    gen = Mock()
    service = Service(executor, {'total sales': 'SELECT sum(amount) FROM sales'}, gen)
    assert service.ask(' Total  SALES ').rows == ((300,),)
    gen.assert_not_called()


def test_generated(executor):
    gen = Mock(return_value='SELECT sum(amount) FROM sales')
    result = Service(executor, {}, gen).ask('revenue?')
    assert result.route == 'generated' and result.rows == ((300,),)
    gen.assert_called_once_with('revenue?', {'sales': ['amount', 'region']})


def test_truncation(executor):
    result = executor.execute('SELECT amount FROM sales ORDER BY amount')
    assert result.rows == ((100,),) and result.truncated


def test_count(executor):
    assert executor.execute('SELECT count(*) FROM sales').rows == ((2,),)


@pytest.mark.parametrize('sql', [
    'DELETE FROM sales', 'PRAGMA database_list', 'ATTACH DATABASE \'x\' AS y',
    'SELECT private_note FROM sales', 'SELECT amount FROM sales WHERE private_note = \'secret\'',
    'SELECT * FROM sales', 'SELECT salary FROM payroll', 'SELECT * FROM leaked',
    'SELECT load_extension(\'x\')', 'SELECT randomblob(1000000)',
    'SELECT amount FROM sales; DROP TABLE sales', 'SELECT * FROM pragma_table_info(\'sales\')',
    'SELECT (SELECT salary FROM payroll)', 'SELECT rowid FROM sales',
])
def test_policy_rejection(executor, sql):
    with pytest.raises(QueryRejected):
        executor.execute(sql)


def test_resource_limit(executor):
    limited = ReadOnlyExecutor(executor.uri.split('?')[0].removeprefix('file://'),
                               Policy({'sales': frozenset({'amount'})}, max_steps=100))
    with pytest.raises(QueryRejected):
        limited.execute('SELECT sum(a.amount*b.amount*c.amount*d.amount*e.amount) FROM sales a, sales b, sales c, sales d, sales e')


def test_no_generator(executor):
    with pytest.raises(QueryRejected):
        Service(executor, {}).ask('unknown')


def test_graph(executor):
    pytest.importorskip('langgraph')
    pytest.importorskip('sqlglot')
    from governed_sql.graph import ask_graph, build_graph, validate_ast
    gen = Mock(return_value='SELECT sum(amount) FROM sales')
    service = Service(executor, {'total': 'SELECT sum(amount) FROM sales'}, gen)
    graph = build_graph(service)
    assert ask_graph(service, graph, 'total').route == 'deterministic'
    gen.assert_not_called()
    assert ask_graph(service, graph, 'revenue?').rows == ((300,),)
    with pytest.raises(QueryRejected):
        validate_ast('SELECT 1; DROP TABLE sales')
    gen.return_value = 'SELECT private_note FROM sales'
    with pytest.raises(QueryRejected):
        ask_graph(service, graph, 'private?')


def test_model_adapter(executor):
    from governed_sql.model import OpenAISQLGenerator
    client = Mock()
    client.chat.completions.create.return_value.choices = [Mock(message=Mock(content='SELECT sum(amount) FROM sales'))]
    service = Service(executor, {}, OpenAISQLGenerator(client, 'private-model'))
    assert service.ask('revenue?').rows == ((300,),)
    messages = client.chat.completions.create.call_args.kwargs['messages']
    assert 'private_note' not in messages[1]['content']
