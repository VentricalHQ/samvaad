import { Component, type ReactNode } from "react";
import { Button } from "@/design-system";

// A bad field or a render bug shows a short message with a Reload, never a blank page. `compact` is for one card in a list.
export class ErrorBoundary extends Component<{ children: ReactNode; compact?: boolean; label?: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) { console.error("render error:", error); }
  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    if (this.props.compact) {
      return <div role="alert" className="rounded-card border border-danger-fg/30 bg-danger-bg p-3 text-sm text-danger-fg">{this.props.label ?? "This item"} could not be shown: {error.message}</div>;
    }
    return (
      <div role="alert" className="mx-auto max-w-xl p-6">
        <div className="rounded-card border border-danger-fg/30 bg-danger-bg p-4 text-danger-fg">
          <p className="font-medium">This page hit a problem and could not be shown.</p>
          <p className="mt-1 break-words text-sm">{error.message}</p>
          <div className="mt-3 flex gap-2"><Button size="sm" variant="secondary" onClick={() => this.setState({ error: null })}>Try again</Button><Button size="sm" variant="secondary" onClick={() => window.location.reload()}>Reload</Button></div>
        </div>
      </div>
    );
  }
}
