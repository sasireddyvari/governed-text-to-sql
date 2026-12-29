from typing import TypedDict

from .engine import QueryRejected, Service


def validate_ast(sql: str):
    from sqlglot import exp, parse
    from sqlglot.errors import ParseError

    if not isinstance(sql, str) or len(sql) > 16_000:
        raise QueryRejected('Invalid SQL')
    try:
        statements = parse(sql, read='sqlite')
    except ParseError:
        raise QueryRejected('Invalid SQL syntax') from None
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise QueryRejected('One SELECT statement is required')
    return sql  # Execute the original text; SQLite remains the authority.


class Plan(TypedDict, total=False):
    question: str
    sql: str | None
    route: str


def build_graph(service: Service):
    from langgraph.graph import END, START, StateGraph

    def template(state: Plan):
        sql = service.template(state['question'])
        return {'sql': sql, 'route': 'deterministic'}

    def generate(state: Plan):
        return {'sql': service.generated_sql(state['question']), 'route': 'generated'}

    def validate(state: Plan):
        return {'sql': validate_ast(state['sql'])}

    graph = StateGraph(Plan)
    graph.add_node('template', template)
    graph.add_node('generate', generate)
    graph.add_node('validate', validate)
    graph.add_edge(START, 'template')
    graph.add_conditional_edges('template', lambda s: 'generate' if s['sql'] is None else 'validate',
                                {'generate': 'generate', 'validate': 'validate'})
    graph.add_edge('generate', 'validate')
    graph.add_edge('validate', END)
    return graph.compile()


def ask_graph(service: Service, graph, question: str):
    state = graph.invoke({'question': question})
    return service.executor.execute(state['sql'], state['route'])
