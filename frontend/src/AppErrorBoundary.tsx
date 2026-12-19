import React from "react";

interface ErrorBoundaryState { hasError: boolean; }

export default class AppErrorBoundary extends React.Component<React.PropsWithChildren, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, info: React.ErrorInfo): void {
    // Keep telemetry free of exception messages, user data, tokens, and response bodies.
    console.error("ProfitForge UI rendering failed.", { componentStack: info.componentStack });
  }

  render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <main role="alert" style={{ maxWidth: 640, margin: "12vh auto", padding: 24, textAlign: "center" }}>
          <h1>ProfitForge could not display this page.</h1>
          <p>The application encountered a display error. Reload the page to try again.</p>
          <button type="button" onClick={() => window.location.reload()}>Reload application</button>
        </main>
      );
    }
    return this.props.children;
  }
}
