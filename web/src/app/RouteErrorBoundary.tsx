import { Component } from "react";

import { ResourceState } from "../components/ResourceState";

import type { ReactNode } from "react";

export class RouteErrorBoundary extends Component<
  { children: ReactNode; errorMessage: string },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <ResourceState
        loading={false}
        error={this.props.errorMessage}
        onRetry={() => {
          // Reload the current URL to get a fresh entry and clear the rejected import.
          window.location.reload();
        }}
      />
    );
  }
}
