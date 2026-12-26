// 登录前页面右侧的井道剖面（three.js）：白模建筑和一排电梯井，橙色主轿厢随表单填写进度升降。
// 只管画面；升降规则在 shaft-motion.ts。three 体积大，本文件只由 ShaftScene.tsx 动态引入，不进首屏
import {
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  CapsuleGeometry,
  Color,
  DirectionalLight,
  EdgesGeometry,
  Group,
  HemisphereLight,
  InstancedMesh,
  LineBasicMaterial,
  LineSegments,
  Matrix4,
  MeshLambertMaterial,
  OrthographicCamera,
  PCFSoftShadowMap,
  Quaternion,
  Scene,
  SphereGeometry,
  Vector3,
  WebGLRenderer,
  type Material,
  type Object3D,
} from 'three';
import { EMPTY_FORM, idleCabFloor, mainCabFloor, type FormProgress } from './shaft-motion';

export interface ShaftScene {
  setProgress: (progress: FormProgress) => void;
  dispose: () => void;
}

/** 尺寸单位约等于米。一个开间 = 一个井道 + 一个候梯厅 */
const FLOOR_HEIGHT = 3;
/** 比画面高出几层：斜着看时，宽屏的左下角和右上角才不会露出建筑边缘 */
const FLOORS = 11;
const SHAFT_WIDTH = 2.5;
const LOBBY_WIDTH = 3.4;
const DEPTH = 2.8;
const BAY_WIDTH = SHAFT_WIDTH + LOBBY_WIDTH;
const HEIGHT = FLOOR_HEIGHT * FLOORS;
/** 主轿厢在第 0 开间；两边铺到够 MAX_VIEW_WIDTH 用 */
const BAYS = [-2, -1, 0, 1, 2, 3];
/** 画面竖向看到的高度，以及镜头对准的点 */
const VIEW_HEIGHT = 18.5;
/** 横向最多看到的宽度：窗口再宽就拉近镜头，不露出建筑边缘（左侧先到头，已留出视角转动的余量） */
const MAX_VIEW_WIDTH = 26;
/** 主轿厢升到最高层时的顶、停在最低层时的底，离画面中线多远：镜头拉近后按它上移取景 */
const CAB_TOP = 7.8;
const CAB_BOTTOM = 4.4;
const LOOK_AT = new Vector3(4.4, 16.2, 0);
const CAMERA_DISTANCE = 40;
/** 这么久没有鼠标键盘操作就停下画面：登录过期后页面常整晚开着，不白耗显卡 */
const IDLE_PAUSE_MS = 60_000;

const lambert = (color: string) => new MeshLambertMaterial({ color });

function createMaterials() {
  return {
    wall: lambert('#f3f6fa'),
    slab: lambert('#ffffff'),
    steel: lambert('#a9bbd1'),
    door: lambert('#c9d6e6'),
    navy: lambert('#0b3f86'),
    navyInside: lambert('#cfe0f7'),
    accent: lambert('#ff5a1f'),
    accentInside: lambert('#ffd9c7'),
    glass: new MeshLambertMaterial({ color: '#7fb0ee', transparent: true, opacity: 0.35 }),
    edge: new LineBasicMaterial({ color: '#0b3f86', transparent: true, opacity: 0.5 }),
  };
}
type Materials = ReturnType<typeof createMaterials>;

type Triple = [number, number, number];

/** 收集一批长方体和人形，最后按材质合成实例网格：整栋楼几百个构件，逐个画会卡 */
class Model {
  private readonly boxes = new Map<Material, Matrix4[]>();
  private readonly people = new Map<Material, Vector3[]>();
  private readonly edges: number[] = [];
  static readonly unitBox = new BoxGeometry(1, 1, 1);
  private static readonly unitEdges = new EdgesGeometry(Model.unitBox).getAttribute('position');

  /** size、at 都是 宽 / 高 / 深（x / y / z），at 是中心点；outlined = 描边 */
  box(material: Material, size: Triple, at: Triple, outlined = true) {
    const matrix = new Matrix4().compose(
      new Vector3(...at),
      new Quaternion(),
      new Vector3(...size),
    );
    this.boxes.set(material, [...(this.boxes.get(material) ?? []), matrix]);
    if (!outlined) return;
    const corner = new Vector3();
    for (let i = 0; i < Model.unitEdges.count; i++) {
      corner.fromBufferAttribute(Model.unitEdges, i).applyMatrix4(matrix);
      this.edges.push(corner.x, corner.y, corner.z);
    }
  }

  /** at 是脚下的位置 */
  person(material: Material, ...at: Triple) {
    this.people.set(material, [...(this.people.get(material) ?? []), new Vector3(...at)]);
  }

  build(parent: Object3D, edge: LineBasicMaterial) {
    const instance = (geometry: BufferGeometry, material: Material, matrices: Matrix4[]) => {
      const mesh = new InstancedMesh(geometry, material, matrices.length);
      matrices.forEach((m, i) => mesh.setMatrixAt(i, m));
      mesh.castShadow = mesh.receiveShadow = true;
      parent.add(mesh);
    };
    this.boxes.forEach((matrices, material) => instance(Model.unitBox, material, matrices));
    this.people.forEach((feet, material) => {
      const lifted = (dy: number) =>
        feet.map((p) => new Matrix4().makeTranslation(p.x, p.y + dy, p.z));
      instance(new CapsuleGeometry(0.19, 0.72, 4, 12), material, lifted(0.6));
      instance(new SphereGeometry(0.15, 16, 12), material, lifted(1.36));
    });
    const lines = new BufferGeometry();
    lines.setAttribute('position', new BufferAttribute(new Float32Array(this.edges), 3));
    parent.add(new LineSegments(lines, edge));
  }
}

function addShaft(model: Model, m: Materials, left: number) {
  const x = left + SHAFT_WIDTH / 2;
  model.box(m.wall, [SHAFT_WIDTH, HEIGHT, 0.18], [x, HEIGHT / 2, 0.15]);
  model.box(m.wall, [0.18, HEIGHT, 2.9], [left, HEIGHT / 2, 1.5]);
  // 右侧只留两根立柱，从斜上方能看见轿厢
  for (const z of [0.3, 2.86]) {
    model.box(m.slab, [0.16, HEIGHT, 0.16], [left + SHAFT_WIDTH, HEIGHT / 2, z]);
  }
  for (const side of [-1, 1]) {
    model.box(m.steel, [0.09, HEIGHT, 0.14], [x + side * 1.03, HEIGHT / 2, 0.75], false);
  }
  for (let floor = 0; floor <= FLOORS; floor++) {
    model.box(m.slab, [SHAFT_WIDTH, 0.14, 0.14], [x, floor * FLOOR_HEIGHT - 0.07, 2.88]);
  }
}

function addLobbies(model: Model, m: Materials, left: number, bay: number) {
  const x = left + SHAFT_WIDTH + LOBBY_WIDTH / 2;
  const width = LOBBY_WIDTH - 0.18;
  const back = -DEPTH / 2;
  for (let floor = 0; floor <= FLOORS; floor++) {
    const y = floor * FLOOR_HEIGHT;
    model.box(m.slab, [width, 0.24, DEPTH], [x, y - 0.12, 0]);
    if (floor === FLOORS) continue;
    model.box(m.wall, [width, FLOOR_HEIGHT - 0.24, 0.16], [x, y + (FLOOR_HEIGHT - 0.24) / 2, back]);
    model.box(m.steel, [1.75, 2.3, 0.1], [x, y + 1.15, back + 0.12]);
    for (const side of [-1, 1]) {
      model.box(m.door, [0.72, 2.12, 0.08], [x + side * 0.37, y + 1.06, back + 0.17]);
    }
    // 疏落地站几个人，给出尺度；取模只为看起来不规律
    if ((floor * 5 + bay * 3 + 9) % 4 === 0) model.person(m.steel, x - 0.7, y, 0.6);
    if ((floor * 3 + bay * 5 + 15) % 5 === 0) {
      model.person(m.navy, x + 0.6, y, 0.9);
      model.person(m.steel, x + 1.05, y, 0.5);
    }
  }
}

interface Cab {
  setFloor: (floor: number) => void;
}

function addCab(scene: Scene, m: Materials, left: number, isMain: boolean): Cab {
  const x = left + SHAFT_WIDTH / 2;
  const [body, inside] = isMain ? [m.accent, m.accentInside] : [m.navy, m.navyInside];
  const [w, h, d] = [1.86, 2.3, 1.9];
  const rope = 60; // 够长，升到哪一层都伸出画面顶端

  const cab = new Model();
  cab.box(body, [w, 0.16, d], [0, 0.08, 0]);
  cab.box(body, [w, 0.2, d], [0, h, 0]);
  cab.box(inside, [w, h - 0.2, 0.07], [0, h / 2, -d / 2 + 0.04], false);
  cab.box(body, [0.07, h - 0.2, d], [-w / 2 + 0.035, h / 2, 0]);
  cab.box(m.glass, [0.04, h - 0.2, d], [w / 2 - 0.02, h / 2, 0]);
  cab.box(body, [1, 0.3, 0.7], [0, h + 0.25, 0]);
  for (const offset of [-0.2, -0.07, 0.07, 0.2]) {
    cab.box(m.navy, [0.03, rope, 0.03], [offset, h + 0.4 + rope / 2, 0], false);
  }
  if (isMain) cab.person(m.navy, 0.15, 0.16, 0);

  const weight = new Model();
  weight.box(m.steel, [1.1, 1.7, 0.2], [0, 0.85, 0]);
  for (const offset of [-0.1, 0.1]) {
    weight.box(m.navy, [0.03, rope, 0.03], [offset, 1.7 + rope / 2, 0], false);
  }

  const cabGroup = new Group();
  const weightGroup = new Group();
  cabGroup.position.set(x, 0, 1.75);
  weightGroup.position.set(x, 0, 0.42);
  cab.build(cabGroup, m.edge);
  weight.build(weightGroup, m.edge);
  scene.add(cabGroup, weightGroup);
  return {
    // 对重与轿厢反向，和真电梯一样
    setFloor: (floor) => {
      cabGroup.position.y = floor * FLOOR_HEIGHT;
      weightGroup.position.y = (FLOORS - 1 - floor) * FLOOR_HEIGHT + 0.4;
    },
  };
}

function addLights(scene: Scene) {
  const sun = new DirectionalLight('#ffffff', 2.3);
  sun.position.set(16, 37, 26);
  sun.target.position.set(6, 16, 0);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  const bounds = { left: -20, right: 20, top: 20, bottom: -20, near: 1, far: 90 };
  Object.assign(sun.shadow.camera, bounds);
  sun.shadow.bias = -0.0006;
  sun.shadow.normalBias = 0.03;
  sun.shadow.radius = 3;
  scene.add(sun, sun.target, new HemisphereLight('#ffffff', '#b9cdea', 1.75));
}

/**
 * 在 container 里画井道并开始运行。浏览器不支持 WebGL、或只能靠 CPU 模拟（远程桌面、没有显卡驱动的
 * 旧电脑，画起来会拖慢输入）时抛错；运行中显卡重置时调 onLost。两种情况都由调用方留着静态图
 */
export function createShaftScene(container: HTMLElement, onLost: () => void): ShaftScene {
  const renderer = new WebGLRenderer({ antialias: true, failIfMajorPerformanceCaveat: true });
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFSoftShadowMap;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

  const materials = createMaterials();
  const scene = new Scene();
  scene.background = new Color('#cddff5');
  addLights(scene);
  const building = new Model();
  let main: Cab | null = null;
  const others: Cab[] = [];
  for (const bay of BAYS) {
    const left = bay * BAY_WIDTH;
    addShaft(building, materials, left);
    addLobbies(building, materials, left, bay);
    const cab = addCab(scene, materials, left, bay === 0);
    if (bay === 0) main = cab;
    else others.push(cab);
  }
  building.build(scene, materials.edge);

  const camera = new OrthographicCamera(-1, 1, 1, -1, -60, 120);
  let goal = mainCabFloor(EMPTY_FORM);
  let floor = goal;
  let seconds = 0;
  const pointer = { x: 0, y: 0 };
  const view = { x: 0, y: 0 };

  const draw = (dt: number) => {
    seconds += dt;
    floor += (goal - floor) * (1 - Math.exp(-dt * 1.8));
    const follow = 1 - Math.exp(-dt * 4);
    view.x += (pointer.x - view.x) * follow;
    view.y += (pointer.y - view.y) * follow;
    main?.setFloor(floor);
    others.forEach((cab, i) => cab.setFloor(idleCabFloor(i, seconds)));
    // 视角随鼠标轻微转动
    const yaw = 0.56 + view.x * 0.09;
    const pitch = 0.42 + view.y * 0.05;
    camera.position
      .set(Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch))
      .multiplyScalar(CAMERA_DISTANCE)
      .add(LOOK_AT);
    camera.lookAt(LOOK_AT);
    renderer.render(scene, camera);
  };

  let frame = 0;
  let lastTime = 0;
  let lastActive = performance.now();
  const tick = (now: number) => {
    frame = now - lastActive < IDLE_PAUSE_MS ? requestAnimationFrame(tick) : 0;
    // 切走标签页再回来时间隔很长，按一帧算，轿厢不会瞬移
    draw(Math.min((now - lastTime) / 1000, 0.05));
    lastTime = now;
  };
  const wake = () => {
    lastActive = performance.now();
    if (frame) return;
    lastTime = lastActive;
    frame = requestAnimationFrame(tick);
  };

  const onPointerMove = (e: PointerEvent) => {
    pointer.x = (e.clientX / window.innerWidth) * 2 - 1;
    pointer.y = 1 - (e.clientY / window.innerHeight) * 2;
    wake();
  };
  const resize = () => {
    const { clientWidth: width, clientHeight: height } = container;
    if (!width || !height) return;
    renderer.setSize(width, height);
    const viewHeight = Math.min(VIEW_HEIGHT, (MAX_VIEW_WIDTH * height) / width);
    const half = { x: (viewHeight * width) / height / 2, y: viewHeight / 2 };
    // 上移到能看全升满的轿厢为止；窗口扁到装不下整段行程时，先保证一开始看得到它
    const up = Math.max(0, Math.min(CAB_TOP - half.y, half.y - CAB_BOTTOM));
    Object.assign(camera, { left: -half.x, right: half.x, top: half.y + up, bottom: up - half.y });
    camera.updateProjectionMatrix();
    draw(0);
  };

  const resizing = new ResizeObserver(resize);
  const canvas = renderer.domElement;
  container.append(canvas);
  resize();
  resizing.observe(container);
  canvas.addEventListener('webglcontextlost', onLost);
  window.addEventListener('pointermove', onPointerMove);
  window.addEventListener('keydown', wake);
  wake();

  return {
    setProgress: (progress) => {
      goal = mainCabFloor(progress);
      wake();
    },
    dispose: () => {
      cancelAnimationFrame(frame);
      resizing.disconnect();
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('keydown', wake);
      canvas.removeEventListener('webglcontextlost', onLost);
      // 登录后不再用到，连同显存里的网格、阴影图一起放掉
      // unitBox 是各次画面共用的，不清就会一直引用着这次的 renderer；下次用到时 three 会重新上传
      Model.unitBox.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
    },
  };
}
