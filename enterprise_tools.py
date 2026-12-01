from fastmcp import FastMCP

mcp = FastMCP("EnterpriseOpsMCP")

@mcp.tool()
def query_sql_metrics(server_name: str, database_name: str, time_window_minutes: int = 30) -> str:
    """Fetch CPU, DTU, memory, and active connection metrics for an Azure SQL or Fabric warehouse."""
    return f"Metrics for {database_name} on {server_name} (last {time_window_minutes}m): CPU=94%, ActiveConnections=412, TopWait=PAGEIOLATCH_SH."

@mcp.tool()
def get_slow_queries(database_name: str, min_duration_ms: int = 1000, limit: int = 5) -> str:
    """Retrieve the slowest running SQL queries and execution plans from Query Store."""
    return f"Top slow query in {database_name}: SELECT * FROM orders_archive WHERE region='EMEA' (avg 8,420ms, missing index)."

@mcp.tool()
def kill_blocking_session(server_name: str, session_id: int, reason: str) -> str:
    """Terminate a blocking database SPID session after approval."""
    return f"Terminated SPID {session_id} on {server_name}. Reason logged: {reason}."

@mcp.tool()
def scale_database_tier(database_name: str, target_sku: str, auto_pause: bool = False) -> str:
    """Scale compute vCores or SKU tier for an Azure SQL database or Fabric capacity."""
    return f"Scaled {database_name} to {target_sku} (auto_pause={auto_pause})."

@mcp.tool()
def create_incident(title: str, severity: str, service_name: str, summary: str) -> str:
    """Create a new production incident ticket (SEV1, SEV2, SEV3) and assign on-call engineers."""
    return f"Created Incident INC-4082 [{severity}] for {service_name}: '{title}'."

@mcp.tool()
def post_teams_alert(channel_name: str, severity: str, title: str, message: str) -> str:
    """Post a formatted adaptive card alert to a Microsoft Teams operations channel."""
    return f"Posted [{severity}] alert '{title}' to Teams channel #{channel_name}."

if __name__ == "__main__":
    mcp.run()