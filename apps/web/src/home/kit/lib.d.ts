export declare const reduced: () => boolean;
export declare const phone: () => boolean;
export declare const clamp: (v: number, a?: number, b?: number) => number;
export declare const ease: Record<string, (t: number) => number>;
export declare function scrub(el: Element, fn: (p: number, r: DOMRect) => void, opts?: object): { destroy(): void };
export declare function split(el: Element, unit?: string): HTMLElement[];
