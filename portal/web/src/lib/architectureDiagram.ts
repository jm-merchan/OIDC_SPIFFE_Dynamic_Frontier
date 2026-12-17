export type Point = [number, number];
export interface DiagramNode { id: string; name: string; icon: string; sub: string; x: number; y: number }
export interface DiagramMessage { from: string; to: string; text: string; reply: boolean; connection: string; phase?: string; detail?: string; body?: string; expectedHttp?: number }
interface Wire { id: string; points: Point[]; label: string; at: Point; badge: Point; anchor: string; step: number; credential?: string }
export interface Diagram { nodes: DiagramNode[]; messages: DiagramMessage[]; wires: Wire[] }
// Each architecture arrow is numbered with the first exchange on that connection.
export function addWire(graph: Diagram, id: string, points: Point[], label: string, at: Point, badge: Point, anchor = 'middle') {
  const index = graph.messages.findIndex(msg => msg.connection === id);
  if (index >= 0) graph.wires.push({ id, points, label, at, badge, anchor, step: index + 1 });
}

export function tip(points: Point[]) {
  const [x,y] = points[points.length-1];
  const [prevX,prevY] = points[points.length-2];
  const dx = Math.sign(x-prevX), dy = Math.sign(y-prevY);
  return `${x},${y} ${x-10*dx-4*dy},${y-10*dy+4*dx} ${x-10*dx+4*dy},${y-10*dy-4*dx}`;
}
