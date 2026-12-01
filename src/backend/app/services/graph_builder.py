import os
import re
import time
from sqlalchemy.orm import Session
from neo4j import GraphDatabase

from app.models.paper import Paper
from app.models.github_repo import GithubRepo
from app.models.patent import Patent
from app.models.dataset import Dataset
from app.models.trend import TrendSignal

STOPWORDS = {
    "system",
    "systems",
    "method",
    "methods",
    "model",
    "models",
    "framework",
    "frameworks",
    "network",
    "networks",
    "application",
    "applications",
    "analysis",
    "study",
    "studies",
    "approach",
    "approaches",
    "data",
    "algorithm",
    "algorithms",
    "research",
    "paper",
    "dataset",
    "datasets",
    "using",
    "based",
    "towards",
    "novel",
    "efficient",
    "learning"
}

GRAMMAR_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", 
    "has", "he", "in", "is", "it", "its", "of", "on", "that", "the", 
    "to", "was", "were", "will", "with", "or", "but", "not", "this", "our"
}

def get_keywords(text: str) -> set[str]:
    if not text:
        return set()
    words = re.findall(r"\b[a-zA-Z]{2,}\b", text.lower())
    keywords = set(words) - GRAMMAR_STOPWORDS - STOPWORDS
    return keywords


class Neo4jClient:
    def __init__(self):
        self.uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
        self.user = os.getenv("NEO4J_USERNAME", "neo4j")
        self.password = os.getenv("NEO4J_PASSWORD", "password")
        self.driver = None
        if self.uri and self.user and self.password:
            try:
                self.driver = GraphDatabase.driver(self.uri, auth=(self.user, self.password))
            except Exception as e:
                print(f"Failed to create Neo4j driver: {e}")

    def close(self):
        if self.driver:
            try:
                self.driver.close()
            except Exception as e:
                print(f"Failed to close Neo4j driver: {e}")

    def check_health(self):
        if not self.driver:
            return {"status": "unavailable", "error": "Neo4j driver is not initialized"}
        try:
            with self.driver.session() as session:
                session.run("RETURN 1")
            return {"status": "healthy"}
        except Exception as e:
            return {"status": "unavailable", "error": str(e)}

    def get_summary(self, project_id: str):
        node_counts = {
            "Paper": 0,
            "Repository": 0,
            "Patent": 0,
            "Dataset": 0,
            "Trend": 0
        }
        rel_count = 0

        if not self.driver:
            return {
                "node_counts": node_counts,
                "relationship_count": 0,
                "error": "Neo4j driver is not initialized"
            }

        try:
            with self.driver.session() as session:
                # Count nodes by label
                query_nodes = """
                MATCH (n) WHERE n.project_id = $project_id
                RETURN labels(n)[0] AS label, count(n) AS count
                """
                result_nodes = session.run(query_nodes, project_id=project_id)
                for record in result_nodes:
                    label = record["label"]
                    if label in node_counts:
                        node_counts[label] = record["count"]

                # Count relationships
                query_rels = """
                MATCH (a)-[r:RELATED_TO]->(b) WHERE a.project_id = $project_id
                RETURN count(r) AS count
                """
                result_rels = session.run(query_rels, project_id=project_id)
                record_rel = result_rels.single()
                if record_rel:
                    rel_count = record_rel["count"]
        except Exception as e:
            print(f"Failed to query Neo4j summary: {e}")
            return {
                "node_counts": node_counts,
                "relationship_count": 0,
                "error": f"Neo4j service unavailable: {e}"
            }

        return {
            "node_counts": node_counts,
            "relationship_count": rel_count
        }

    def get_graph_insights(self, project_id: str):
        insights = {
            "node_counts": {
                "Paper": 0,
                "Repository": 0,
                "Patent": 0,
                "Dataset": 0,
                "Trend": 0
            },
            "relationship_count": 0,
            "top_connected": [],
            "statistics": {
                "avg_overlap": 0.0,
                "max_overlap": 0
            },
            "most_connected_paper": None,
            "most_connected_repo": None,
            "most_connected_dataset": None
        }
        if not self.driver:
            return insights

        try:
            with self.driver.session() as session:
                # 1. Summary
                summary = self.get_summary(project_id)
                if "error" not in summary:
                    insights["node_counts"] = summary.get("node_counts", {})
                    insights["relationship_count"] = summary.get("relationship_count", 0)

                # 2. Top connected entities
                q_top = """
                MATCH (n) WHERE n.project_id = $project_id
                OPTIONAL MATCH (n)-[r:RELATED_TO]-()
                RETURN n.title AS title, labels(n)[0] AS type, count(r) AS degree
                ORDER BY degree DESC
                LIMIT 5
                """
                res_top = session.run(q_top, project_id=project_id)
                for record in res_top:
                    insights["top_connected"].append({
                        "title": record["title"] or "Unnamed",
                        "type": record["type"] or "Unknown",
                        "degree": record["degree"]
                    })

                # 3. Statistics (Average overlap, max overlap)
                q_stats = """
                MATCH (a)-[r:RELATED_TO]->(b) WHERE a.project_id = $project_id
                RETURN avg(r.overlap_count) AS avg_overlap, max(r.overlap_count) AS max_overlap
                """
                res_stats = session.run(q_stats, project_id=project_id)
                rec_stats = res_stats.single()
                if rec_stats:
                    insights["statistics"]["avg_overlap"] = rec_stats["avg_overlap"] or 0.0
                    insights["statistics"]["max_overlap"] = rec_stats["max_overlap"] or 0

                # 4. Centrality breakdowns (Paper, Repository, Dataset)
                q_m_paper = """
                MATCH (p:Paper) WHERE p.project_id = $project_id
                OPTIONAL MATCH (p)-[r:RELATED_TO]-()
                WITH p, count(r) AS degree
                ORDER BY degree DESC
                LIMIT 1
                RETURN p.title AS title
                """
                r_paper = session.run(q_m_paper, project_id=project_id).single()
                if r_paper and r_paper["title"]:
                    insights["most_connected_paper"] = r_paper["title"]

                q_m_repo = """
                MATCH (r:Repository) WHERE r.project_id = $project_id
                OPTIONAL MATCH (r)-[rel:RELATED_TO]-()
                WITH r, count(rel) AS degree
                ORDER BY degree DESC
                LIMIT 1
                RETURN r.title AS title
                """
                r_repo = session.run(q_m_repo, project_id=project_id).single()
                if r_repo and r_repo["title"]:
                    insights["most_connected_repo"] = r_repo["title"]

                q_m_dataset = """
                MATCH (d:Dataset) WHERE d.project_id = $project_id
                OPTIONAL MATCH (d)-[rel:RELATED_TO]-()
                WITH d, count(rel) AS degree
                ORDER BY degree DESC
                LIMIT 1
                RETURN d.title AS title
                """
                r_dataset = session.run(q_m_dataset, project_id=project_id).single()
                if r_dataset and r_dataset["title"]:
                    insights["most_connected_dataset"] = r_dataset["title"]

        except Exception as e:
            print(f"Failed to query Neo4j graph insights: {e}")
            insights["error"] = str(e)
        return insights



LABELS = ("Paper", "Repository", "Patent", "Dataset", "Trend")
MIN_OVERLAP = 3


class GraphUnavailable(RuntimeError):
    pass


def _graph_nodes(db: Session, project_id: str) -> list[dict]:
    rows = []

    def add(label, obj, name, desc, topic):
        rows.append({"label": label, "id": str(obj.id), "title": name or "",
                     "text": f"{name or ''} {(desc or '')[:400]}", "topic": topic})

    for p in db.query(Paper).filter(Paper.project_id == project_id):
        add("Paper", p, p.title, p.abstract, None)
    for r in db.query(GithubRepo).filter(GithubRepo.project_id == project_id):
        add("Repository", r, r.repo_name, r.description, None)
    for pat in db.query(Patent).filter(Patent.project_id == project_id, Patent.is_verified == True):  # noqa: E712
        add("Patent", pat, pat.title, pat.abstract, pat.topic)
    for d in db.query(Dataset).filter(Dataset.project_id == project_id):
        add("Dataset", d, d.name, d.description, d.topic)
    for t in db.query(TrendSignal).filter(TrendSignal.project_id == project_id):
        add("Trend", t, t.title, t.description, t.topic)
    return rows


def compute_relationships(nodes: list[dict], topic_words: set[str], min_overlap: int = MIN_OVERLAP) -> list[dict]:
    """Pairs sharing >= min_overlap distinctive keywords (topic words excluded,
    since every node shares those and they would link everything to everything)."""
    kws = [get_keywords(n["text"]) - topic_words for n in nodes]
    rels = []
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            overlap = kws[i] & kws[j]
            if len(overlap) >= min_overlap:
                rels.append({"a_label": nodes[i]["label"], "a": nodes[i]["id"],
                             "b_label": nodes[j]["label"], "b": nodes[j]["id"],
                             "count": len(overlap), "keywords": sorted(overlap)[:15]})
    return rels


def build_graph(db: Session, project_id: str, topic: str | None = None):
    start_time = time.time()
    nodes = _graph_nodes(db, project_id)
    counts = {label: sum(1 for n in nodes if n["label"] == label) for label in LABELS}
    result = {
        "papers": counts["Paper"], "repositories": counts["Repository"], "patents": counts["Patent"],
        "datasets": counts["Dataset"], "trends": counts["Trend"],
        "nodes_processed": 0, "relationships_processed": 0,
    }
    if topic is None:
        from app.models.project import Project
        proj = db.query(Project).filter(Project.id == project_id).first()
        topic = proj.topic if proj else ""
    rels = compute_relationships(nodes, get_keywords(topic or ""))

    client = Neo4jClient()
    if not client.driver:
        result["error"] = "Neo4j driver could not be created"
        return result
    try:
        with client.driver.session() as session:
            session.run("RETURN 1")
            for label in LABELS:
                session.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE")
            for label in LABELS:
                batch = [{"id": n["id"], "title": n["title"], "topic": n["topic"]} for n in nodes if n["label"] == label]
                if batch:
                    session.run(
                        f"UNWIND $rows AS row MERGE (n:{label} {{id: row.id}}) "
                        "SET n.title = row.title, n.name = row.title, n.project_id = $project_id, n.topic = row.topic",
                        rows=batch, project_id=project_id,
                    )
            groups: dict = {}
            for r in rels:
                groups.setdefault((r["a_label"], r["b_label"]), []).append(r)
            for (la, lb), batch in groups.items():
                session.run(
                    f"UNWIND $rows AS row MATCH (a:{la} {{id: row.a}}), (b:{lb} {{id: row.b}}) "
                    "MERGE (a)-[r:RELATED_TO]->(b) SET r.overlap_count = row.count, r.overlap_keywords = row.keywords",
                    rows=batch,
                )
    except Exception as e:  # noqa: BLE001
        result["error"] = f"Neo4j service unavailable: {e}"
        return result
    finally:
        client.close()

    result["nodes_processed"] = len(nodes)
    result["relationships_processed"] = len(rels)
    result["seconds"] = round(time.time() - start_time, 3)
    return result
