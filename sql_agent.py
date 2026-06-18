import re
import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_community.agent_toolkits import SQLDatabaseToolkit
from langchain_community.utilities import SQLDatabase
from langchain_core.messages import HumanMessage
from mypackage import finder, userinput


def _normalise_col(name: str) -> str:
    name = name.lower()
    name = name.replace(' & ', '_and_')
    name = name.replace(',', '')
    name = name.replace('%', '_pct')
    name = re.sub(r"[\s\-]+", '_', name)
    name = name.replace("'s", 's')
    return name.strip('_')


def _build_db() -> SQLDatabase:
    csv_path = finder.get_git_root() + "/data/products_seed.csv"
    df = pd.read_csv(csv_path, sep=';', encoding='utf-8', decimal=',')
    df.columns = [_normalise_col(c) for c in df.columns]

    bool_cols = [c for c in df.columns if c not in (
        'product_name', 'product_description', 'product_group',
        'product_family', 'acmes_corresponding_product_family',
        'fat_content_minimum_pct', 'fat_content_maximum_pct',
        'protein_content_minimum_pct', 'protein_content_maximum_pct',
    )]
    for col in bool_cols:
        df[col] = df[col].apply(lambda v: True if str(v).strip().lower() == 'x' else False)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    df.to_sql('products', con=engine, index=False, if_exists='replace')
    return SQLDatabase(engine)


db = _build_db()

model = init_chat_model(
    model="ministral-3",
    model_provider="ollama",
    verbose=True,
    stop=["\n\n"],
    temperature=0.0,
    max_tokens=1024,
)

toolkit = SQLDatabaseToolkit(db=db, llm=model)
tools = toolkit.get_tools()

system_prompt = """
    You are an agent designed to interact with a SQL database.
    Given an input question, create a syntactically correct {dialect} query to run,
    then look at the results of the query and return the answer. Unless the user
    specifies a specific number of examples they wish to obtain, always limit your
    query to at most {top_k} results.

    You can order the results by a relevant column to return the most interesting
    examples in the database. Never query for all the columns from a specific table,
    only ask for the relevant columns given the question.

    You MUST double check your query before executing it. If you get an error while
    executing a query, rewrite the query and try again.

    DO NOT make any DML statements (INSERT, UPDATE, DELETE, DROP etc.) to the
    database.

    To start you should ALWAYS look at the tables in the database to see what you
    can query. Do NOT skip this step.

    Then you should query the schema of the most relevant tables.
""".format(
    dialect=db.dialect,
    top_k=3,
)

agent = create_agent(model, tools, system_prompt=system_prompt)


def main():
    """
    Initialize and run the SQL agent for database querying.

    This function sets up an interactive chat loop that allows users to query
    the products database using natural language. The agent converts user
    questions into SQL queries, executes them, and returns the results.
    """
    print("Starting SQL agent...")

    exit_conditions = (":q", "quit", "exit")
    while True:
        user_query = userinput.get_user_input(
            "Post your question! (Or quit with ':q')",
            default="How many products are in the products table?",
        )
        if user_query in exit_conditions:
            break
        else:
            agent_input = {"messages": [HumanMessage(content=user_query)]}
            for event in agent.stream(agent_input, stream_mode="values"):  # type: ignore[arg-type]
                event["messages"][-1].pretty_print()


if __name__ == "__main__":
    main()
