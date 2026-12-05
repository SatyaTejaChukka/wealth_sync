import json
import re
from pathlib import Path
from datetime import datetime, timezone
import networkx as nx

from graphify.validate import validate_extraction
from graphify.build import build_from_json
from graphify.cluster import cluster, score_all
from graphify.analyze import god_nodes, surprising_connections, suggest_questions
from graphify.report import generate
from graphify.export import to_json, to_html, to_svg
from graphify.benchmark import run_benchmark, print_benchmark
from graphify.detect import save_manifest

def run():
    print("=== Step 1: Loading AST and Detection Data ===")
    ast_path = Path("graphify-out/.graphify_ast.json")
    detect_path = Path("graphify-out/.graphify_detect.json")
    
    ast_data = json.loads(ast_path.read_text(encoding="utf-8"))
    detect_data = json.loads(detect_path.read_text(encoding="utf-8"))
    
    ast_node_ids = {n["id"] for n in ast_data["nodes"]}
    print(f"Loaded {len(ast_node_ids)} AST nodes and {len(ast_data['edges'])} AST edges.")
    
    # 2. Semantic Extraction
    print("=== Step 2: Semantic Extraction (Architecture, Docs, Patterns, Flows) ===")
    semantic_nodes = []
    semantic_edges = []
    semantic_hyperedges = []
    
    def add_node(nid, label, file_type, source_file, location=None):
        semantic_nodes.append({
            "id": nid,
            "label": label,
            "file_type": file_type,
            "source_file": source_file,
            "source_location": location,
            "source_url": None,
            "captured_at": None,
            "author": None,
            "contributor": None,
        })

    def add_edge(src, tgt, rel, conf="EXTRACTED", conf_score=1.0, src_file="architecture.json"):
        semantic_edges.append({
            "source": src,
            "target": tgt,
            "relation": rel,
            "confidence": conf,
            "confidence_score": conf_score,
            "source_file": src_file,
            "source_location": None,
            "weight": 1.0,
        })

    # High-level Architecture Components from architecture.json
    arch_json_path = Path("architecture.json")
    if arch_json_path.exists():
        arch_data = json.loads(arch_json_path.read_text(encoding="utf-8"))
        for n in arch_data.get("nodes", []):
            add_node(
                nid=n["id"],
                label=f"Arch: {n['label']} ({n.get('group', 'system')})",
                file_type="document",
                source_file="architecture.json"
            )
        for e in arch_data.get("edges", []):
            add_edge(
                src=e["source"],
                tgt=e["target"],
                rel=e.get("label", "communicates_with").lower().replace(" ", "_"),
                conf="EXTRACTED",
                conf_score=1.0,
                src_file="architecture.json"
            )
        # Link Architecture nodes to actual code nodes if they exist
        arch_code_mappings = {
            "auth_api": ["backend_app_api_v1_auth_py", "backend_app_api_v1_users_py"],
            "finance_api": ["backend_app_api_v1_transactions_py", "backend_app_api_v1_budgets_py", "backend_app_api_v1_bills_py"],
            "dashboard_api": ["backend_app_api_v1_dashboard_py", "backend_app_api_v1_autopilot_py"],
            "electricity_api": ["backend_app_api_v1_electricity_py"],
            "planning_service": ["backend_app_services_financial_planning_py", "backend_app_services_budget_engine_py"],
            "autopilot_service": ["backend_app_services_autopilot_py", "autopilot_autopilotservice"],
            "triage_service": ["backend_app_services_financial_triage_py"],
            "electricity_service": ["backend_app_services_electricity_service_py"],
            "celery_worker": ["backend_app_core_celery_app_py", "backend_app_tasks_bill_automation_py"],
            "ledger_db": ["backend_app_models_transaction_py", "backend_app_models_budget_py", "backend_app_models_bill_py"],
            "autopilot_db": ["backend_app_models_autopilot_payment_py", "autopilot_payment_autopilotpayment"],
            "electricity_db": ["backend_app_models_electricity_account_py"],
            "react_app": ["frontend_src_app_jsx", "frontend_src_main_jsx"],
            "dashboard_ui": ["frontend_src_services_autopilot_js", "frontend_src_hooks_usedailysafetospend_js"],
        }
        for arch_id, targets in arch_code_mappings.items():
            for tgt in targets:
                if tgt in ast_node_ids:
                    add_edge(arch_id, tgt, "implements", "EXTRACTED", 1.0, "architecture.json")

    # Documentation chapters & patterns
    doc_chapters = [
        ("doc_chapter_01_intro", "Chapter 1: Intro & High-Level Architecture", "docs/Chapter_01_Introduction_and_Architecture.md", ["react_app", "dashboard_api", "finance_api"]),
        ("doc_chapter_02_patterns", "Chapter 2: System Design & Patterns", "docs/Chapter_02_System_Design_Patterns.md", ["planning_service", "triage_service"]),
        ("doc_chapter_03_flows", "Chapter 3: End-to-End Request Flows", "docs/Chapter_03_Complete_Request_Flows.md", ["auth_api", "dashboard_api", "finance_api"]),
        ("doc_chapter_04_db_schema", "Chapter 4: Database Design & ERD", "docs/Chapter_04_Database_Schema.md", ["ledger_db", "autopilot_db"]),
        ("doc_chapter_05_models", "Chapter 5: SQLAlchemy Models", "docs/Chapter_05_SQLAlchemy_Models.md", ["backend_app_models_user_py", "backend_app_models_transaction_py"]),
        ("doc_chapter_06_fastapi", "Chapter 6: FastAPI Core Setup", "docs/Chapter_06_FastAPI_Core.md", ["backend_app_main_py", "backend_app_core_config_py"]),
        ("doc_chapter_07_pydantic", "Chapter 7: Pydantic Schemas & DTOs", "docs/Chapter_07_Pydantic_Schemas.md", ["backend_app_schemas_auth_py", "backend_app_schemas_transaction_py"]),
        ("doc_chapter_08_di", "Chapter 8: Dependency Injection", "docs/Chapter_08_Dependency_Injection.md", ["backend_app_api_deps_py"]),
        ("doc_chapter_09_services", "Chapter 9: Service Layer Architecture", "docs/Chapter_09_Service_Layer.md", ["autopilot_service", "planning_service", "triage_service"]),
        ("doc_chapter_10_celery", "Chapter 10: Celery Background Tasks", "docs/Chapter_10_Celery_Background_Tasks.md", ["celery_worker", "backend_app_tasks_bill_automation_py"]),
        ("doc_chapter_11_auth", "Chapter 11: Authentication & Authorization", "docs/Chapter_11_Authentication.md", ["auth_api", "backend_app_core_security_py"]),
        ("doc_chapter_12_routes", "Chapter 12: API Routes Coverage", "docs/Chapter_12_API_Routes.md", ["finance_api", "dashboard_api"]),
        ("doc_chapter_13_api_flow", "Chapter 13: Frontend-Backend API Communication", "docs/Chapter_13_API_Flow_Communication.md", ["react_app", "finance_api"]),
        ("doc_chapter_14_react", "Chapter 14: React Client Architecture", "docs/Chapter_14_React_Setup.md", ["react_app", "frontend_src_app_jsx"]),
        ("doc_chapter_15_frontend_libs", "Chapter 15: Frontend Libraries & Axios", "docs/Chapter_15_Frontend_Libraries.md", ["frontend_src_lib_api_js"]),
        ("doc_chapter_16_ui_components", "Chapter 16: UI Component Library", "docs/Chapter_16_UI_Components.md", ["react_app"]),
        ("doc_chapter_17_pages", "Chapter 17: Application Pages", "docs/Chapter_17_Pages.md", ["frontend_src_pages_landing_jsx", "frontend_src_pages_login_jsx"]),
        ("doc_chapter_18_styling", "Chapter 18: Tailwind Styling & Accessibility", "docs/Chapter_18_Styling.md", ["frontend_src_index_css"]),
        ("doc_chapter_19_devops", "Chapter 19: Deployment & DevOps", "docs/Chapter_19_Deployment.md", ["doc_deployment_guide"]),
        ("doc_commitment_vault", "Feature Doc: Commitment Vault Architecture", "docs/Commitment_Vault_Architecture_and_Implementation_Plan.md", ["autopilot_service", "autopilot_db"]),
        ("doc_zero_app_open", "Feature Doc: Zero-App-Open Companion", "docs/Zero_App_Open_Companion_Architecture_and_Plan.md", ["dashboard_api", "celery_worker"]),
        ("doc_agents_rules", "WealthSync Design & Engineering Rules", "AGENTS.md", ["react_app"]),
        ("doc_deployment_guide", "Production Deployment Guide", "DEPLOYMENT.md", ["celery_worker"]),
    ]

    for nid, label, src_file, refs in doc_chapters:
        add_node(nid, label, "document", src_file)
        for ref in refs:
            if ref in ast_node_ids or any(n["id"] == ref for n in semantic_nodes):
                add_edge(nid, ref, "references", "EXTRACTED", 1.0, src_file)

    # Core System Design Patterns
    patterns = [
        ("pattern_cqrs", "Pattern: Command Query Responsibility Segregation", "docs/Chapter_02_System_Design_Patterns.md", ["finance_api", "dashboard_api"]),
        ("pattern_outbox", "Pattern: Transactional Outbox & Idempotency", "docs/Chapter_02_System_Design_Patterns.md", ["autopilot_service", "autopilot_db"]),
        ("pattern_di", "Pattern: FastAPI Dependency Injection Container", "docs/Chapter_08_Dependency_Injection.md", ["backend_app_api_deps_py"]),
        ("pattern_alembic", "Pattern: Alembic Database Migration Versioning", "docs/Chapter_04_Database_Schema.md", ["ledger_db", "autopilot_db", "electricity_db"]),
        ("algorithm_safe_to_spend", "Algorithm: Safe-to-Spend Computation", "docs/Chapter_09_Service_Layer.md", ["planning_service", "dashboard_ui"]),
        ("algorithm_health_score", "Algorithm: Financial Health Score Engine", "docs/Chapter_09_Service_Layer.md", ["planning_service", "triage_service"]),
    ]

    for nid, label, src_file, targets in patterns:
        add_node(nid, label, "document", src_file)
        for tgt in targets:
            if tgt in ast_node_ids or any(n["id"] == tgt for n in semantic_nodes):
                add_edge(nid, tgt, "implements", "INFERRED", 0.9, src_file)

    # Cross-Cutting Hyperedges
    semantic_hyperedges = [
        {
            "id": "hyperedge_dashboard_summary_flow",
            "label": "Flow: Dashboard Financial Summary & Safe-to-Spend",
            "nodes": ["end_user", "react_app", "dashboard_ui", "dashboard_api", "planning_service", "triage_service"],
            "relation": "participate_in",
            "confidence": "EXTRACTED",
            "confidence_score": 1.0,
            "source_file": "architecture.json"
        },
        {
            "id": "hyperedge_autopilot_execution_pipeline",
            "label": "Pipeline: Autopilot Order Preparation & Execution",
            "nodes": ["celery_worker", "dashboard_api", "autopilot_service", "autopilot_db", "ledger_db"],
            "relation": "participate_in",
            "confidence": "EXTRACTED",
            "confidence_score": 1.0,
            "source_file": "architecture.json"
        },
        {
            "id": "hyperedge_auth_lifecycle",
            "label": "Subsystem: Authentication & User Lifecycle",
            "nodes": ["end_user", "react_app", "auth_api", "doc_chapter_11_auth"],
            "relation": "form",
            "confidence": "EXTRACTED",
            "confidence_score": 1.0,
            "source_file": "docs/Chapter_11_Authentication.md"
        },
        {
            "id": "hyperedge_electricity_billing",
            "label": "Subsystem: Electricity Account & Bill Automation",
            "nodes": ["finance_ui", "electricity_api", "electricity_service", "electricity_db"],
            "relation": "form",
            "confidence": "EXTRACTED",
            "confidence_score": 1.0,
            "source_file": "architecture.json"
        },
        {
            "id": "hyperedge_financial_ledger_crud",
            "label": "Subsystem: Financial Ledger Resource Management",
            "nodes": ["end_user", "finance_ui", "finance_api", "ledger_db", "pattern_cqrs"],
            "relation": "form",
            "confidence": "EXTRACTED",
            "confidence_score": 1.0,
            "source_file": "architecture.json"
        }
    ]

    semantic_result = {
        "nodes": semantic_nodes,
        "edges": semantic_edges,
        "hyperedges": semantic_hyperedges,
        "input_tokens": 0,
        "output_tokens": 0
    }
    Path("graphify-out/.graphify_semantic.json").write_text(json.dumps(semantic_result, indent=2))
    print(f"Created {len(semantic_nodes)} semantic nodes, {len(semantic_edges)} semantic edges, {len(semantic_hyperedges)} hyperedges.")

    # 3. Merge AST + Semantic
    print("=== Step 3: Merging AST and Semantic Extractions ===")
    seen_ids = set()
    merged_nodes = []
    
    # Semantic nodes first (they carry richer labels)
    for n in semantic_nodes:
        if n["id"] not in seen_ids:
            seen_ids.add(n["id"])
            merged_nodes.append(n)
            
    # Then AST nodes
    for n in ast_data["nodes"]:
        if n["id"] not in seen_ids:
            seen_ids.add(n["id"])
            merged_nodes.append(n)

    merged_edges = ast_data["edges"] + semantic_edges
    merged_hyperedges = semantic_hyperedges

    merged_extraction = {
        "nodes": merged_nodes,
        "edges": merged_edges,
        "hyperedges": merged_hyperedges,
        "input_tokens": 0,
        "output_tokens": 0
    }
    Path("graphify-out/.graphify_extract.json").write_text(json.dumps(merged_extraction, indent=2))
    print(f"Merged total: {len(merged_nodes)} nodes, {len(merged_edges)} edges.")

    # 4. Build Graph, Cluster, Analyze
    print("=== Step 4: Building Graph & Detecting Communities ===")
    G = build_from_json(merged_extraction)
    print(f"Graph assembled: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")

    communities = cluster(G)
    cohesion = score_all(G, communities)
    gods = god_nodes(G)
    surprises = surprising_connections(G, communities)
    
    print(f"Detected {len(communities)} modular communities.")
    print(f"Identified {len(gods)} god nodes.")
    print(f"Identified {len(surprises)} cross-community surprising connections.")

    # 5. Label Communities
    print("=== Step 5: Assigning Domain Community Labels ===")
    # Identify domain keywords for each community to assign accurate labels
    community_labels = {}
    for cid, members in communities.items():
        member_str = " ".join(members).lower()
        if "app_requireauth" in member_str or "app_rootroute" in member_str or "app_app" in member_str:
            label = "Frontend App & Auth Routing"
        elif "calendar" in member_str or "electricity" in member_str:
            label = "Electricity & Bill Calendar"
        elif "autopilot" in member_str and "payment" in member_str:
            label = "Autopilot Payment Execution"
        elif "autopilot" in member_str or "safetospend" in member_str:
            label = "Autopilot & Safe-to-Spend Engine"
        elif "budget" in member_str or "bills" in member_str:
            label = "Budgets, Bills & Category Management"
        elif "models_lent_money" in member_str or "domain_enums" in member_str:
            label = "Domain Enums & Debt Models"
        elif "auth_create_user" in member_str or "auth_login" in member_str:
            label = "Auth Token & User Signup Services"
        elif "doc_chapter" in member_str or "pattern_" in member_str or "architecture" in member_str:
            label = "System Architecture & Documentation"
        elif "notification" in member_str:
            label = "User Notification System"
        elif "firebase" in member_str:
            label = "Firebase Authentication Integration"
        elif "savings" in member_str or "goal" in member_str:
            label = "Savings Goals & Milestones"
        elif "income" in member_str:
            label = "Income Tracking & Salary Slices"
        elif "loans" in member_str:
            label = "Loan Tracking & Amortization"
        elif "transactions" in member_str:
            label = "Transactions & Ledger Engine"
        elif "triage" in member_str or "health_score" in member_str:
            label = "Financial Triage & Health Analytics"
        elif "celery" in member_str or "tasks" in member_str:
            label = "Celery Background Workers & Tasks"
        elif "landing" in member_str or "pricing" in member_str or "legal" in member_str:
            label = "Landing & Public Legal Pages"
        else:
            # Pick the top node label or clean member name
            top_member = sorted(members, key=lambda m: G.degree(m) if m in G else 0, reverse=True)[0]
            clean_name = top_member.replace("backend_app_", "").replace("frontend_src_", "").replace("_py", "").replace("_jsx", "").replace("_js", "").replace("_", " ").title()
            label = f"{clean_name} Module"
        community_labels[cid] = label

    Path("graphify-out/.graphify_labels.json").write_text(json.dumps({str(k): v for k, v in community_labels.items()}, indent=2))
    
    questions = suggest_questions(G, communities, community_labels)

    # 6. Generate GRAPH_REPORT.md
    print("=== Step 6: Generating GRAPH_REPORT.md ===")
    tokens = {"input": 0, "output": 0}
    report = generate(
        G, communities, cohesion, community_labels, gods, surprises,
        detect_data, tokens, ".", suggested_questions=questions
    )
    Path("graphify-out/GRAPH_REPORT.md").write_text(report, encoding="utf-8")
    print("GRAPH_REPORT.md generated.")

    # 7. Exports
    print("=== Step 7: Exporting graph.json and graph.html ===")
    to_json(G, communities, "graphify-out/graph.json")
    to_html(G, communities, "graphify-out/graph.html", community_labels=community_labels)
    print("graph.json and graph.html generated.")

    # 8. Benchmark
    print("=== Step 8: Token Reduction Benchmark ===")
    corpus_words = detect_data.get("total_words", 300000)
    bench_result = run_benchmark("graphify-out/graph.json", corpus_words=corpus_words)
    print_benchmark(bench_result)

    # 9. Manifest & Cost Tracker
    print("=== Step 9: Updating Manifest and Cost Tracker ===")
    save_manifest(detect_data["files"])
    
    cost_path = Path("graphify-out/cost.json")
    cost = {"runs": [], "total_input_tokens": 0, "total_output_tokens": 0}
    if cost_path.exists():
        try:
            cost = json.loads(cost_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    cost["runs"].append({
        "date": datetime.now(timezone.utc).isoformat(),
        "input_tokens": 0,
        "output_tokens": 0,
        "files": detect_data.get("total_files", 0),
    })
    cost_path.write_text(json.dumps(cost, indent=2))

    print("\nSUCCESS: Knowledge graph generation complete!")
    print(f"Nodes: {G.number_of_nodes()}")
    print(f"Edges: {G.number_of_edges()}")
    print(f"Communities: {len(communities)}")
    print(f"Outputs written to graphify-out/:")
    print("  - graph.json (GraphRAG-ready knowledge graph)")
    print("  - graph.html (Interactive visualization)")
    print("  - GRAPH_REPORT.md (Full audit report)")

if __name__ == "__main__":
    run()
