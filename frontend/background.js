(() => {
  const canvas = document.getElementById('resource-scene') || document.createElement('canvas');
  canvas.id = 'resource-scene';
  canvas.className = 'scene-canvas';
  canvas.setAttribute('aria-hidden', 'true');
  if (!canvas.isConnected) document.body.prepend(canvas);

  // Keep the network scene visible if WebGL or the Three.js CDN is unavailable.
  // This lightweight SVG fallback is static on low-power and reduced-motion devices.
  const fallbackScene = document.createElement('div');
  fallbackScene.className = 'scene-fallback';
  fallbackScene.setAttribute('aria-hidden', 'true');
  fallbackScene.innerHTML = '<svg viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="routeGlow" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#4d9c70" stop-opacity=".15"/><stop offset=".5" stop-color="#2b9b67" stop-opacity=".68"/><stop offset="1" stop-color="#8dbf9a" stop-opacity=".24"/></linearGradient><linearGradient id="cityTint" x2="0" y2="1"><stop stop-color="#d7e8d9" stop-opacity=".62"/><stop offset="1" stop-color="#bad4c2" stop-opacity=".2"/></linearGradient></defs><g fill="url(#cityTint)" stroke="#82ad8e" stroke-opacity=".22"><path d="M-40 660 100 580l115 66v148L80 875-40 805z"/><path d="m108 575 112-65 121 70v146l-120 69-113-66z"/><path d="m1030 610 126-73 145 83v150l-139 81-132-77z"/><path d="m1220 520 102-59 142 82v164l-123 70-121-71z"/><path d="m85 580 23-15v-88l50-29 51 30v88l22 13v19l-73 42-73-42z"/><path d="m254 518 30-18v-112l65-38 67 39v113l22 15v19l-94 54-90-52z"/><path d="m1090 580 22-13v-98l54-31 56 32v97l20 13v18l-77 45-75-44z"/><path d="m1268 486 29-16v-117l65-37 65 37v117l25 15v19l-95 55-89-52z"/></g><g fill="none" stroke="url(#routeGlow)" stroke-width="4"><path d="M160 690C290 530 380 540 520 570S760 680 900 575 1110 490 1285 580"/><path d="M260 730C390 655 435 380 620 390s220 250 360 248 180-110 270-144"/><path d="M520 570c70 90 40 180 170 210s160-15 205-205"/></g><g fill="#f9fff8" stroke="#48966b" stroke-width="5"><circle cx="160" cy="690" r="12"/><circle cx="520" cy="570" r="10"/><circle cx="900" cy="575" r="11"/><circle cx="1285" cy="580" r="12"/><circle cx="620" cy="390" r="9"/></g><g fill="#5caa7b" opacity=".42"><circle cx="160" cy="690" r="25"/><circle cx="520" cy="570" r="22"/><circle cx="900" cy="575" r="24"/><circle cx="1285" cy="580" r="26"/></g><path d="M0 790c210-55 336 35 517-10s318-64 490 0 266 38 433-20" fill="none" stroke="#97bda0" stroke-opacity=".24" stroke-width="2"/></svg>';
  document.body.prepend(fallbackScene);

  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'scene-toggle';
  button.setAttribute('aria-pressed', 'false');
  button.setAttribute('aria-label', 'Toggle 3D background');
  button.title = 'Toggle 3D background';
  button.innerHTML = '<span aria-hidden="true"><svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 20 7.5 12 12 4 7.5 12 3Z"/><path d="m4 12 8 4.5 8-4.5M4 16.5 12 21l8-4.5"/><circle cx="12" cy="12" r="1.2" fill="currentColor" stroke="none"/></svg></span><span class="scene-toggle-label">3D background: off</span>';
  const mountButton = () => {
    const host = document.querySelector('.appearance-motion-slot');
    if (!host) return;
    host.append(button);
    observer.disconnect();
  };
  const observer = new MutationObserver(mountButton);
  observer.observe(document.body, { childList: true, subtree: true });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountButton, { once: true });
  else requestAnimationFrame(mountButton);

  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const lowPower = (navigator.deviceMemory && navigator.deviceMemory <= 4) ||
    (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 4) || window.innerWidth < 700;
  let preference = 'auto';
  try { preference = localStorage.getItem('resource-ai-scene-motion') || 'auto'; } catch (_) {}
  let running = preference === 'on' || (preference === 'auto' && !lowPower && !reduced.matches);
  let renderer, scene, camera, city, drawFrame, frame = 0, pointerX = 0, pointerY = 0;
  const setState = () => {
    document.body.dataset.sceneMotion = running ? 'on' : 'off';
    button.setAttribute('aria-pressed', String(running));
    button.querySelector('.scene-toggle-label').textContent = `3D background: ${running ? 'on' : 'off'}`;
  };
  if (reduced.matches) {
    button.disabled = true;
    button.title = 'Animated background disabled by your reduced-motion setting';
    button.setAttribute('aria-label', button.title);
  }
  const fallback = () => { document.body.dataset.scene = 'fallback'; };

  function startScene() {
    if (!running || !window.THREE) return;
    if (renderer) { requestAnimationFrame(drawFrame); return; }
    try {
      const T = window.THREE;
      scene = new T.Scene();
      camera = new T.PerspectiveCamera(34, innerWidth / innerHeight, 0.1, 100);
      camera.position.set(10, 10, 16);
      camera.lookAt(0, 0, 0);
      renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: false, powerPreference: 'low-power' });
      renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.35));
      renderer.setSize(innerWidth, innerHeight, false);
      renderer.outputColorSpace = T.SRGBColorSpace;
      scene.add(new T.HemisphereLight(0xf5ffe9, 0x64816c, 2.1));
      const sun = new T.DirectionalLight(0xffe8bc, 2.2);
      sun.position.set(-7, 12, 6);
      scene.add(sun);

      const ground = new T.Mesh(new T.PlaneGeometry(46, 34), new T.MeshStandardMaterial({ color: 0xcddfce, roughness: 1, transparent: true, opacity: 0.24 }));
      ground.rotation.x = -Math.PI / 2;
      ground.position.y = -1.25;
      scene.add(ground);
      city = new T.Group();
      scene.add(city);
      const blocks = [[-8,-4,2.6,2.1,3.4],[-5,-1,2,2.3,4.8],[-2,-5,2.6,2.1,2.5],[2,-3,2.1,2.3,3.8],[6,-5,2.5,2,2.8],[8,1,2.2,2.2,4.5],[4,5,2.5,2.1,3],[-2,5,2.3,2.2,4.2],[-7,4,2.6,2,2.4]];
      blocks.forEach(([x,z,w,d,h], i) => {
        const material = new T.MeshStandardMaterial({ color: i % 2 ? 0xe7eee4 : 0xd9e7da, roughness: 0.82, transparent: true, opacity: 0.46 });
        const building = new T.Mesh(new T.BoxGeometry(w,h,d), material);
        building.position.set(x, -1.25+h/2, z);
        city.add(building);
        const roof = new T.Mesh(new T.BoxGeometry(w*0.78,0.08,d*0.78), new T.MeshStandardMaterial({ color: 0x91b99a, roughness: 0.7, transparent: true, opacity: 0.52 }));
        roof.position.set(x,-1.25+h+0.05,z);
        city.add(roof);
      });

      const hubs = [[-8,0,0],[0,0,1],[8,0,-1],[3,0,7]];
      const hubPoints = hubs.map(([x,y,z]) => new T.Vector3(x,y,z));
      hubPoints.forEach((p, i) => {
        const node = new T.Mesh(new T.SphereGeometry(i === 0 ? 0.3 : 0.23, 12, 10), new T.MeshStandardMaterial({ color: i === 0 ? 0x1e7e52 : 0x57a77b, emissive: 0x246c49, emissiveIntensity: 0.32, transparent: true, opacity: 0.8 }));
        node.position.copy(p);
        city.add(node);
        const ring = new T.Mesh(new T.TorusGeometry(0.49,0.025,6,32), new T.MeshBasicMaterial({ color: 0x5baa79, transparent: true, opacity: 0.38 }));
        ring.rotation.x = Math.PI/2;
        ring.position.copy(p);
        city.add(ring);
      });
      [[0,1],[1,2],[1,3],[0,3]].forEach(([a,b], i) => {
        const start = hubPoints[a].clone(); start.y += 0.12;
        const end = hubPoints[b].clone(); end.y += 0.12;
        const curve = new T.CatmullRomCurve3([start,new T.Vector3((start.x+end.x)/2,1.15 + (i%2)*0.35,(start.z+end.z)/2),end]);
        city.add(new T.Mesh(new T.TubeGeometry(curve,36,0.025,5,false), new T.MeshBasicMaterial({ color: 0x41a873, transparent: true, opacity: 0.34 })));
      });
      document.body.dataset.scene = 'webgl';
      const resize = () => { if (!renderer) return; camera.aspect=innerWidth/innerHeight; camera.updateProjectionMatrix(); renderer.setSize(innerWidth,innerHeight,false); };
      window.addEventListener('resize', resize, { passive:true });
      window.addEventListener('pointermove', event => { pointerX=(event.clientX/innerWidth-.5)*2; pointerY=(event.clientY/innerHeight-.5)*2; }, { passive:true });
      drawFrame = () => {
        if (!running || !renderer) return;
        frame++;
        city.rotation.y += (pointerX*0.018-city.rotation.y)*0.014;
        city.rotation.x += (-pointerY*0.012-city.rotation.x)*0.014;
        camera.position.x = 10 + Math.sin(frame*0.00065)*0.16;
        camera.position.z = 16 + Math.cos(frame*0.00055)*0.13;
        camera.lookAt(0,0,0);
        renderer.render(scene,camera);
        requestAnimationFrame(drawFrame);
      };
      requestAnimationFrame(drawFrame);
    } catch (_) { renderer = null; fallback(); }
  }

  function loadThree() {
    if (window.THREE) return startScene();
    const existing = document.querySelector('script[data-resource-three]');
    if (existing) { existing.addEventListener('load', startScene, { once:true }); return; }
    const script = document.createElement('script');
    script.dataset.resourceThree = 'true';
    script.src = '/static/vendor/three.min.js';
    script.onload = startScene;
    script.onerror = fallback;
    document.head.append(script);
  }
  button.addEventListener('click', () => {
    if (reduced.matches) return;
    running = !running;
    try { localStorage.setItem('resource-ai-scene-motion', running ? 'on' : 'off'); } catch (_) {}
    setState();
    if (running) loadThree();
    else if (renderer) renderer.setAnimationLoop(null);
  });
  reduced.addEventListener?.('change', event => { if (event.matches) { running=false; setState(); if (renderer) renderer.setAnimationLoop(null); fallback(); } });
  setState();
  fallback();
  if (running) loadThree();
})();
