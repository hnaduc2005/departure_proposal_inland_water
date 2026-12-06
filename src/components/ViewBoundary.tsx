import { Component, type ReactNode } from 'react';

export class ViewBoundary extends Component<{ children: ReactNode }, { message: string | null }> {
  state = { message: null as string | null };
  static getDerivedStateFromError(error: unknown) {
    return { message: error instanceof Error ? error.message : 'Không tải được thành phần giao diện.' };
  }
  render() {
    if (this.state.message !== null) return <div className="page-container"><section className="card" role="alert">
      <h2>Không thể tải màn hình</h2><p>Hãy tải lại giao diện để kết nối lại với chương trình.</p>
      <button type="button" className="btn-primary" onClick={() => window.location.reload()}>Tải lại giao diện</button>
      <details><summary>Chi tiết lỗi</summary><p>{this.state.message}</p></details>
    </section></div>;
    return this.props.children;
  }
}
