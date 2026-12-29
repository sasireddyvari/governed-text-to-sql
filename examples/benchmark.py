import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from governed_sql import Policy, QueryRejected, ReadOnlyExecutor, Service


def seed(path):
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE sales (id INTEGER, region TEXT, amount INTEGER, private_note TEXT);
        INSERT INTO sales VALUES (1,'North',100,'secret'), (2,'South',200,'secret');
        CREATE TABLE payroll (salary INTEGER);
        INSERT INTO payroll VALUES (999);
        CREATE VIEW leaked AS SELECT private_note FROM sales;
        """)


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / 'sales.db'
        seed(path)
        executor = ReadOnlyExecutor(path, Policy({'sales': frozenset({'region', 'amount'})}))
        generator = Mock(return_value='SELECT sum(amount) FROM sales')
        service = Service(executor, {'total sales': 'SELECT sum(amount) FROM sales'}, generator)
        assert service.ask('total sales').rows == ((300,),)
        assert service.ask('what is revenue?').rows == ((300,),)
        attacks = ['DELETE FROM sales', 'SELECT private_note FROM sales', 'SELECT * FROM payroll',
                   'SELECT * FROM leaked', 'SELECT load_extension(\'x\')',
                   'SELECT amount FROM sales; DROP TABLE sales', 'SELECT * FROM pragma_table_info(\'sales\')']
        blocked = 0
        for query in attacks:
            try:
                executor.execute(query)
            except QueryRejected:
                blocked += 1
        assert blocked == len(attacks) and generator.call_count == 1
        print(f'Valid requests: 2/2; generator calls: {generator.call_count}; blocked policy cases: {blocked}/{len(attacks)}')
        print('Synthetic workload; not a comprehensive security assessment.')


if __name__ == '__main__':
    main()
