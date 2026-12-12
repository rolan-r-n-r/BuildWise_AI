import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Icon } from './Icon';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
  onReset?: () => void;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    error: null,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('BuildWise component error caught by boundary:', error, errorInfo);
  }

  public reset = () => {
    this.setState({ hasError: false, error: null });
    this.props.onReset?.();
  };

  public render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
      }
      return (
        <div
          role="alert"
          className="fixed inset-0 z-[1300] flex items-center justify-center p-4 bg-black/55 select-none"
        >
          <div className="w-full max-w-md vibrancy-panel rounded-[16px] border border-[var(--panel-border-color)] shadow-2xl p-6 text-center space-y-4">
            <div className="w-11 h-11 rounded-[9px] bg-[var(--semantic-red)]/12 border border-[var(--semantic-red)]/25 text-[var(--semantic-red-ink)] mx-auto flex items-center justify-center">
              <Icon name="alert-triangle" size={22} />
            </div>
            <div>
              <h3 className="text-[16px] font-bold text-[var(--text-1)]">
                Unable to load component
              </h3>
              <p className="text-[12px] text-[var(--text-2)] mt-1">
                {this.state.error?.message || 'An unexpected rendering error occurred.'}
              </p>
            </div>
            <button
              type="button"
              onClick={this.reset}
              className="px-4 h-9 bg-[var(--accent)] text-white text-[13px] font-semibold rounded-[9px] hover:brightness-110 active:brightness-95 transition-[background-color,filter] cursor-pointer"
            >
              Dismiss
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

export default ErrorBoundary;
