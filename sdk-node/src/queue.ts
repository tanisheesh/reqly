/**
 * First in, first out, for the events waiting to be sent. An array's `splice(0, 1)` moves every
 * element behind it, which with a full queue (the collector down) cost tens of microseconds per
 * request. Here taking from the front moves an index, and the array is compacted once half of it
 * is spent, so each event is moved at most once on average.
 */
export class EventQueue<T> {
  private items: (T | undefined)[] = [];
  private head = 0;

  get length(): number {
    return this.items.length - this.head;
  }

  push(item: T): void {
    this.items.push(item);
  }

  /** Removes and returns up to `count` of the oldest items. */
  take(count: number): T[] {
    const end = Math.min(this.head + count, this.items.length);
    const taken = this.items.slice(this.head, end) as T[];
    this.advance(end);
    return taken;
  }

  /** Removes up to `count` of the oldest items without copying them. */
  drop(count: number): void {
    this.advance(Math.min(this.head + count, this.items.length));
  }

  clear(): void {
    this.items = [];
    this.head = 0;
  }

  private advance(end: number): void {
    this.items.fill(undefined, this.head, end); // free the events now, not at the next compaction
    this.head = end;
    if (this.head * 2 >= this.items.length) {
      this.items = this.items.slice(this.head);
      this.head = 0;
    }
  }
}
