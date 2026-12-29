import json

from .engine import QueryRejected


class OpenAISQLGenerator:
    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def __call__(self, question: str, schema: dict) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {'role': 'system', 'content': 'Return one SQLite SELECT statement only. '
                 'Use only the supplied tables and columns. Do not use markdown.'},
                {'role': 'user', 'content': json.dumps({'schema': schema, 'question': question})},
            ],
        )
        sql = response.choices[0].message.content
        if not isinstance(sql, str):
            raise QueryRejected('Generator returned no SQL')
        return sql
