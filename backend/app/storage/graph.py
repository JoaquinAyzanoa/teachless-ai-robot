"""Queries for versioned evidence, using keys assigned by this application."""

from neo4j import GraphDatabase

RELATIONS = frozenset({
    "DERIVED_FROM", "APPLIED", "USED", "MEASURES", "SUPPORTED_BY", "GROUNDED_IN",
    "CONSULTED", "PRODUCED_BY", "SUPERSEDES", "IN_REVISION", "PARAMETER_OF",
    "IN_FRAME", "GOVERNED_BY", "CHECKED_BY", "CHECKS_GEOMETRY",
    "SUGGESTS",
})
LABELS = frozenset({
    "Point", "Calculation", "Rule", "Measurement", "HistoricalProgram",
    "Decision", "SourceEvent", "AgentMemory", "Assignment", "Dimension",
    "Parameter", "Feature", "PartRevision", "Frame", "Policy", "SimulationBatch", "CapabilityCheck",
    "RecoveryProcedure", "ProcedureSource",
})


class Graph:
    def __init__(self, uri):
        self.driver = GraphDatabase.driver(uri, auth=None, connection_timeout=2,
                                           max_transaction_retry_time=2)

    def close(self):
        self.driver.close()

    def install(self):
        with self.driver.session() as session:
            session.run("CREATE CONSTRAINT evidence_key IF NOT EXISTS "
                        "FOR (n:Evidence) REQUIRE n.key IS UNIQUE").consume()

    def project(self, nodes, edges):
        def write(tx):
            for key, label, props in nodes:
                if label not in LABELS:
                    raise ValueError(f"Unknown evidence label {label}")
                tx.run(f"MERGE (n:Evidence {{key:$key}}) SET n:{label}, n += $props",
                       key=key, props=props).consume()
            for source, relation, dest in edges:
                if relation not in RELATIONS:
                    raise ValueError(f"Unknown evidence relation {relation}")
                row = tx.run(
                    f"""MATCH (source:Evidence {{key:$source}}), (dest:Evidence {{key:$dest}})
                    MERGE (source)-[:{relation}]->(dest) RETURN count(*) AS linked""",
                    source=source, dest=dest,
                ).single()
                if not row or row["linked"] != 1:
                    raise ValueError("Evidence source is not projected yet")

        with self.driver.session() as session:
            session.execute_write(write)

    def read(self, root_key):
        with self.driver.session() as session:
            result = session.run(
                """MATCH path=(root:Evidence {key:$key})-[*0..5]->(:Evidence)
                   RETURN nodes(path) AS nodes, relationships(path) AS edges LIMIT 100""",
                key=root_key,
            )
            nodes, edges = {}, {}
            for row in result:
                for node in row["nodes"]:
                    data = dict(node)
                    key = data.pop("key")
                    nodes[key] = {"id": key, "type": sorted(node.labels - {"Evidence"})[0], **data}
                for relation in row["edges"]:
                    a, b = [node["key"] for node in relation.nodes]
                    key = f"{a}:{relation.type}:{b}"
                    edges[key] = {"id": key, "source": a, "target": b, "label": relation.type}
        if root_key not in nodes:
            return None
        return {"root_id": root_key, "nodes": list(nodes.values()), "edges": list(edges.values())}
