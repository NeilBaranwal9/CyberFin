"""Graph Database Abstraction Layer supporting Neo4j and deterministic NetworkX fallback."""
from __future__ import annotations

import logging
import os
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List

import community.community_louvain as community_louvain
import networkx as nx

logger = logging.getLogger(__name__)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

try:
    from neo4j import GraphDatabase
    NEO4J_AVAILABLE = True
except ImportError:
    GraphDatabase = None  # type: ignore[assignment]
    NEO4J_AVAILABLE = False


def _validate_cypher_identifier(value: str, kind: str) -> str:
    if not _IDENT_RE.match(value):
        raise ValueError(f"Invalid Cypher {kind}: {value!r}")
    return value


class GraphDatabaseInterface(ABC):
    """Abstract interface for graph database operations."""

    @abstractmethod
    def add_node(self, node_id: str, node_type: str, **properties: Any) -> None:
        raise NotImplementedError

    @abstractmethod
    def add_edge(self, from_node: str, to_node: str, edge_type: str, **properties: Any) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_neighbors(self, node_id: str) -> List[str]:
        raise NotImplementedError

    @abstractmethod
    def get_node_degree(self, node_id: str) -> int:
        raise NotImplementedError

    @abstractmethod
    def detect_communities(self) -> Dict[str, int]:
        raise NotImplementedError

    @abstractmethod
    def get_stats(self) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def clear(self) -> None:
        raise NotImplementedError


class Neo4jGraphDatabase(GraphDatabaseInterface):
    """Neo4j graph database implementation."""

    def __init__(self, uri: str, user: str, password: str) -> None:
        if GraphDatabase is None:
            raise RuntimeError("neo4j driver is not installed")
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        try:
            self._verify_connection()
        except Exception:
            self.driver.close()
            raise
        logger.info("Connected to Neo4j at %s", uri)

    def _verify_connection(self) -> None:
        with self.driver.session() as session:
            result = session.run("RETURN 1 AS test")
            result.single()

    def close(self) -> None:
        if self.driver is not None:
            self.driver.close()

    def add_node(self, node_id: str, node_type: str, **properties: Any) -> None:
        label = _validate_cypher_identifier(node_type, "label")
        with self.driver.session() as session:
            query = f"MERGE (n:{label} {{id: $node_id}}) SET n += $properties RETURN n"
            session.run(query, node_id=node_id, properties=properties)

    def add_edge(self, from_node: str, to_node: str, edge_type: str, **properties: Any) -> None:
        rel_type = _validate_cypher_identifier(edge_type, "relationship type")
        with self.driver.session() as session:
            query = (
                "MATCH (a {id: $from_node}) MATCH (b {id: $to_node}) "
                f"MERGE (a)-[r:{rel_type}]->(b) SET r += $properties RETURN r"
            )
            session.run(query, from_node=from_node, to_node=to_node, properties=properties)

    def get_neighbors(self, node_id: str) -> List[str]:
        with self.driver.session() as session:
            result = session.run(
                "MATCH (n {id: $node_id})--(neighbor) RETURN DISTINCT neighbor.id AS neighbor_id",
                node_id=node_id,
            )
            return [record["neighbor_id"] for record in result]

    def get_node_degree(self, node_id: str) -> int:
        with self.driver.session() as session:
            record = session.run(
                "MATCH (n {id: $node_id})--(neighbor) RETURN count(DISTINCT neighbor) AS degree",
                node_id=node_id,
            ).single()
            return int(record["degree"]) if record else 0

    def detect_communities(self) -> Dict[str, int]:
        with self.driver.session() as session:
            try:
                session.run("CALL gds.graph.project('muleNetwork', '*', '*')")
                result = session.run(
                    "CALL gds.louvain.stream('muleNetwork') "
                    "YIELD nodeId, communityId "
                    "RETURN gds.util.asNode(nodeId).id AS node_id, communityId"
                )
                communities = {record["node_id"]: int(record["communityId"]) for record in result}
                session.run("CALL gds.graph.drop('muleNetwork')")
                return communities
            except Exception as exc:
                logger.info("Neo4j GDS unavailable (%s); falling back to NetworkX Louvain.", type(exc).__name__)
                return self._detect_communities_fallback()

    def _detect_communities_fallback(self) -> Dict[str, int]:
        graph = nx.Graph()
        with self.driver.session() as session:
            result = session.run("MATCH (a)-[]-(b) RETURN a.id AS from_node, b.id AS to_node")
            for record in result:
                graph.add_edge(record["from_node"], record["to_node"])
        if graph.number_of_nodes() == 0:
            return {}
        return community_louvain.best_partition(graph, random_state=42)

    def get_stats(self) -> Dict[str, Any]:
        with self.driver.session() as session:
            node_count = int(session.run("MATCH (n) RETURN count(n) AS node_count").single()["node_count"])
            edge_count = int(session.run("MATCH ()-[r]->() RETURN count(r) AS edge_count").single()["edge_count"])
            type_result = session.run("MATCH (n) RETURN labels(n)[0] AS node_type, count(n) AS count")
            node_types = {record["node_type"]: int(record["count"]) for record in type_result}
            return {
                "nodes": node_count,
                "edges": edge_count,
                "node_types": node_types,
                "database": "Neo4j",
            }

    def clear(self) -> None:
        with self.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")


class NetworkXGraphDatabase(GraphDatabaseInterface):
    """NetworkX in-memory graph implementation."""

    def __init__(self) -> None:
        self.graph = nx.Graph()
        self.node_types: Dict[str, str] = {}

    def close(self) -> None:
        return None

    def add_node(self, node_id: str, node_type: str, **properties: Any) -> None:
        self.graph.add_node(node_id, node_type=node_type, **properties)
        self.node_types[node_id] = node_type

    def add_edge(self, from_node: str, to_node: str, edge_type: str, **properties: Any) -> None:
        self.graph.add_edge(from_node, to_node, edge_type=edge_type, **properties)

    def get_neighbors(self, node_id: str) -> List[str]:
        if node_id in self.graph:
            return list(self.graph.neighbors(node_id))
        return []

    def get_node_degree(self, node_id: str) -> int:
        if node_id in self.graph:
            return int(self.graph.degree(node_id))
        return 0

    def detect_communities(self) -> Dict[str, int]:
        if self.graph.number_of_nodes() == 0:
            return {}
        return community_louvain.best_partition(self.graph, random_state=42)

    def get_stats(self) -> Dict[str, Any]:
        type_counts: Dict[str, int] = {}
        for _, node_type in self.node_types.items():
            type_counts[node_type] = type_counts.get(node_type, 0) + 1
        return {
            "nodes": self.graph.number_of_nodes(),
            "edges": self.graph.number_of_edges(),
            "node_types": type_counts,
            "database": "NetworkX (in-memory)",
        }

    def clear(self) -> None:
        self.graph.clear()
        self.node_types.clear()

    def get_networkx_graph(self) -> nx.Graph:
        return self.graph


class GraphDatabaseFactory:
    """Factory creating Neo4j when requested and reachable, otherwise NetworkX."""

    @staticmethod
    def create(use_neo4j: bool = True) -> GraphDatabaseInterface:
        neo4j_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
        neo4j_user = os.getenv("NEO4J_USER", "neo4j")
        neo4j_password = os.getenv("NEO4J_PASSWORD", "password")

        if use_neo4j and NEO4J_AVAILABLE:
            try:
                return Neo4jGraphDatabase(neo4j_uri, neo4j_user, neo4j_password)
            except Exception as exc:
                logger.warning("Could not connect to Neo4j (%s); falling back to NetworkX.", type(exc).__name__)

        return NetworkXGraphDatabase()


if __name__ == "__main__":
    db = GraphDatabaseFactory.create(use_neo4j=os.getenv("USE_NEO4J", "false").lower() == "true")
    db.clear()
    db.add_node("ACC_001", "Account", risk_score=85)
    db.add_node("ACC_002", "Account", risk_score=45)
    db.add_node("IP_192.168.1.1", "IP", location="India")
    db.add_node("BEN_SG_001", "Beneficiary", country="Singapore")
    db.add_edge("ACC_001", "IP_192.168.1.1", "ACCESSED_FROM")
    db.add_edge("ACC_001", "BEN_SG_001", "SENT_TO", amount=45000)
    db.add_edge("ACC_002", "BEN_SG_001", "SENT_TO", amount=48000)
    print("Stats:", db.get_stats())
    print("Communities:", len(set(db.detect_communities().values())))
