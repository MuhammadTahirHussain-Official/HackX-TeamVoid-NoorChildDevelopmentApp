export interface ToastItem {
  id: number;
  text: string;
  tone: 'info' | 'error';
}

class Toasts {
  items = $state<ToastItem[]>([]);
  #next = 1;
  show(text: string, tone: ToastItem['tone'] = 'info', ms = 3000): number {
    const id = this.#next++;
    this.items = [...this.items, { id, text, tone }];
    setTimeout(() => this.dismiss(id), ms);
    return id;
  }
  dismiss(id: number): void {
    this.items = this.items.filter((t) => t.id !== id);
  }
}

export const toasts = new Toasts();
