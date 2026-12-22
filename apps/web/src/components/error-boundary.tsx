import { Component, type ErrorInfo, type ReactNode } from "react";

import { ErrorState } from "./panel-states";

interface Props {
  name: string;
  children: ReactNode;
}

/** Keeps a crash in one panel from taking down the workspace. */
export class ErrorBoundary extends Component<Props, { error: unknown }> {
  override state = { error: null as unknown };

  static getDerivedStateFromError(error: unknown) {
    return { error };
  }

  override componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error(`The ${this.props.name} panel crashed.`, error, info.componentStack);
  }

  override render() {
    if (this.state.error === null) return this.props.children;
    return <ErrorState error={this.state.error} onRetry={() => this.setState({ error: null })} />;
  }
}
