import { Component } from 'react';

// A failed optional chunk must not take down chat or force a reload.
export default class DeferredBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch() {
    window.dispatchEvent(new Event('msng:lazy-load-error'));
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}
