import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Button } from './ui'

/** Keeps a failure in one panel away from the rest of the page. */
export class ErrorBoundary extends Component<{ what: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(error, info.componentStack)
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div role="alert" className="rounded-box bg-dusk p-5">
        <p className="mb-3">{this.props.what} couldn’t be shown. Your blankets are safe on the board.</p>
        <Button look="quiet" onClick={() => this.setState({ failed: false })}>
          Show it again
        </Button>
      </div>
    )
  }
}
