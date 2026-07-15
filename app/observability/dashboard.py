"""
Rich terminal dashboard for the autonomous agent.

Prints a formatted box to the terminal on each agent cycle. This is the
primary demo interface — a client watching the terminal during a screen share
immediately understands what the system is doing and deciding.
"""

from datetime import datetime, timezone

from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich import box

from app.state.agent_state import AgentState

_console = Console()


class AgentDashboard:
    """Prints formatted cycle status panels to the terminal using Rich."""

    def print_startup_banner(self) -> None:
        """Print the startup banner when the agent first launches."""
        banner = Text()
        banner.append("  ON-CHAIN AI AGENT\n", style="bold white")
        banner.append("  Autonomous DeFi Executor — Ethereum Sepolia Testnet\n", style="dim")
        banner.append("  LLaMA 3 70B (Groq) · Uniswap V3 · LangGraph\n", style="dim cyan")

        _console.print(Panel(banner, box=box.DOUBLE, border_style="bright_blue", padding=(0, 2)))

    def print_cycle_start(self, cycle_number: int, timestamp: str) -> None:
        """
        Print the cycle header when a new agent cycle begins.

        Args:
            cycle_number: The current cycle number.
            timestamp: ISO-8601 cycle start time.
        """
        _console.print(
            f"\n[bold cyan]─── CYCLE #{cycle_number}[/bold cyan]  "
            f"[dim]{timestamp}[/dim]"
        )

    def print_market_snapshot(self, state: AgentState) -> None:
        """
        Print market signal section of the cycle dashboard.

        Args:
            state: AgentState with eth_price_usd, fear_greed_index, etc.
        """
        change = state.get("eth_price_change_1h", 0.0)
        change_color = "green" if change >= 0 else "red"
        change_sign = "+" if change >= 0 else ""
        sentiment = state.get("sentiment_label", "neutral").replace("_", " ").title()
        fg = state.get("fear_greed_index", 50)

        if fg <= 30:
            fg_color = "red"
        elif fg <= 60:
            fg_color = "yellow"
        else:
            fg_color = "green"

        content = (
            f"[bold]ETH Price:[/bold]    [white]${state.get('eth_price_usd', 0):,.2f}[/white]  "
            f"[{change_color}]({change_sign}{change:.2f}% 1h)[/{change_color}]\n"
            f"[bold]Liquidity:[/bold]    [white]${state.get('pool_liquidity_usd', 0):,.0f} USD[/white]\n"
            f"[bold]24h Volume:[/bold]   [white]${state.get('volume_24h_usd', 0):,.0f} USD[/white]\n"
            f"[bold]Fear/Greed:[/bold]   [{fg_color}]{fg}/100  {sentiment}[/{fg_color}]"
        )
        _console.print(Panel(content, title="[bold blue]MARKET SIGNALS[/bold blue]", box=box.SIMPLE))

    def print_risk_evaluation(self, state: AgentState) -> None:
        """
        Print the risk evaluation section.

        Args:
            state: AgentState with risk_score, risk_flags, position_size_eth.
        """
        risk = state.get("risk_score", 0.0)
        if risk < 0.3:
            risk_color, risk_label = "green", "LOW"
        elif risk < 0.5:
            risk_color, risk_label = "yellow", "MODERATE"
        elif risk < 0.7:
            risk_color, risk_label = "orange3", "HIGH"
        else:
            risk_color, risk_label = "red", "CRITICAL"

        flags = state.get("risk_flags", [])
        flags_str = ", ".join(flags) if flags else "None"
        cb = state.get("circuit_breaker_active", False)
        cb_str = "[red bold]ACTIVE[/red bold]" if cb else "[green]Inactive[/green]"

        content = (
            f"[bold]Risk Score:[/bold]       [{risk_color}]{risk:.2f}  [{risk_label}][/{risk_color}]\n"
            f"[bold]Flags:[/bold]            [yellow]{flags_str}[/yellow]\n"
            f"[bold]Circuit Breaker:[/bold]  {cb_str}\n"
            f"[bold]Position Size:[/bold]    [white]{state.get('position_size_eth', 0):.6f} ETH[/white]"
        )
        _console.print(Panel(content, title="[bold yellow]RISK EVALUATION[/bold yellow]", box=box.SIMPLE))

    def print_decision(self, state: AgentState) -> None:
        """
        Print the LLM decision output.

        Args:
            state: AgentState with decision, decision_confidence, decision_summary.
        """
        decision = state.get("decision", "HOLD")
        confidence = state.get("decision_confidence", 0.0)
        summary = state.get("decision_summary", "")

        if decision == "BUY":
            decision_color = "green bold"
        elif decision == "SELL":
            decision_color = "red bold"
        else:
            decision_color = "white bold"

        conf_bar = "█" * int(confidence * 10) + "░" * (10 - int(confidence * 10))
        content = (
            f"[bold]Action:[/bold]     [{decision_color}]{decision}[/{decision_color}]  "
            f"[dim]confidence: {confidence:.2f}  [{conf_bar}][/dim]\n"
            f"[bold]Summary:[/bold]    [italic]{summary}[/italic]"
        )
        _console.print(Panel(content, title="[bold magenta]DECISION[/bold magenta]", box=box.SIMPLE))

    def print_execution(self, state: AgentState) -> None:
        """
        Print the execution result or skip reason.

        Args:
            state: AgentState with trade_executed, tx_hash, tx_status, execution_reason.
        """
        executed = state.get("trade_executed", False)
        tx_status = state.get("tx_status", "skipped")
        reason = state.get("execution_reason", "")
        tx_hash = state.get("tx_hash", "")

        if executed and tx_status == "success":
            status_str = "[green bold]EXECUTED — SUCCESS[/green bold]"
            detail = f"[dim]tx: {tx_hash[:20]}...[/dim]  gas={state.get('gas_used', 0):,}"
        elif executed and tx_status == "failed":
            status_str = "[red bold]EXECUTED — FAILED[/red bold]"
            detail = f"[red]{reason}[/red]"
        else:
            status_str = "[dim]SKIPPED[/dim]"
            detail = f"[dim]{reason}[/dim]"

        content = f"[bold]Status:[/bold]  {status_str}\n[bold]Detail:[/bold]  {detail}"
        _console.print(Panel(content, title="[bold cyan]EXECUTION[/bold cyan]", box=box.SIMPLE))

    def print_cycle_complete(self, state: AgentState, latency_ms: float) -> None:
        """
        Print the cycle completion summary with latency.

        Args:
            state: Final AgentState.
            latency_ms: Total cycle time in milliseconds.
        """
        errors = state.get("errors", [])
        error_str = f"  [yellow]⚠  {len(errors)} error(s)[/yellow]" if errors else ""

        _console.print(
            f"[dim]  ─── Cycle complete in [white]{latency_ms:,.0f}ms[/white]{error_str} ───[/dim]"
        )
