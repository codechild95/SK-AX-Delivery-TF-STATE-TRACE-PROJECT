from fastmcp import FastMCP

mcp = FastMCP(name="analysis_test")

@mcp.tool()
def hello(name: str) -> str:
    """
    This is a tool that says, "Hello!"
    """
    return f"Hello ! analysis_test ! {name} !"

if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="0.0.0.0", port=80)
