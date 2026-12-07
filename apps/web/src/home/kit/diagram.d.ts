type Diagram = { play(): void; pause(): void; destroy(): void };
declare const dg: { mount(el: HTMLElement, spec: object, opts?: { iconBase?: string }): Diagram };
export default dg;
