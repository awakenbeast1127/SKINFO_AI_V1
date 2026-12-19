const header = document.querySelector('.site-header');
const navToggle = document.querySelector('.nav-toggle');
const navLinks = document.querySelector('#nav-links');
const revealElements = document.querySelectorAll('.reveal');
const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

document.documentElement.classList.add('js');

function setMenuOpen(isOpen) {
  navLinks.classList.toggle('is-open', isOpen);
  navToggle.setAttribute('aria-expanded', String(isOpen));
  navToggle.setAttribute('aria-label', isOpen ? 'Close menu' : 'Open menu');
}

navToggle.addEventListener('click', () => {
  setMenuOpen(!navLinks.classList.contains('is-open'));
});

document.querySelectorAll('a[href^="#"]').forEach((link) => {
  link.addEventListener('click', (event) => {
    const target = document.getElementById(link.getAttribute('href').slice(1));
    if (!target) return;

    event.preventDefault();
    setMenuOpen(false);
    target.scrollIntoView({
      behavior: prefersReducedMotion ? 'auto' : 'smooth',
      block: 'start',
    });
  });
});

function updateHeaderShadow() {
  header.classList.toggle('is-scrolled', window.scrollY > 8);
}

window.addEventListener('scroll', updateHeaderShadow, { passive: true });
updateHeaderShadow();

function showRevealElement(element) {
  element.classList.add('is-visible');
}

if ('IntersectionObserver' in window) {
  const revealObserver = new IntersectionObserver(
    (entries, observer) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        showRevealElement(entry.target);
        observer.unobserve(entry.target);
      });
    },
    { threshold: 0.15 }
  );

  revealElements.forEach((element) => revealObserver.observe(element));
} else {
  revealElements.forEach(showRevealElement);
}

/* =========================================
   SKINFO AI — NEURAL CONSTELLATION
========================================= */

function initConstellation() {
  const canvas = document.querySelector('.constellation-canvas');

  if (!canvas || prefersReducedMotion) return;

  const context = canvas.getContext('2d');
  if (!context) return;

  const visual = canvas.closest('.hero-visual');

  const motionQuery = window.matchMedia('(hover: hover) and (pointer: fine)');
  const isMobile = !motionQuery.matches;

  let width = 0;
  let height = 0;
  let animationFrame = null;
  let isVisible = true;
  let mouse = { x: -1000, y: -1000 };

  const particles = [];
  const particleCount = isMobile ? 35 : 65;
  const connectionDistance = 145;

  function resizeCanvas() {
    const rect = visual.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    width = rect.width;
    height = rect.height;

    canvas.width = width * dpr;
    canvas.height = height * dpr;

    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;

    context.setTransform(dpr, 0, 0, dpr, 0, 0);

    particles.length = 0;

    for (let i = 0; i < particleCount; i++) {
      particles.push({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.25,
        vy: (Math.random() - 0.5) * 0.25,
        radius: Math.random() * 1.6 + 0.5,
        phase: Math.random() * Math.PI * 2,
      });
    }
  }

  function draw() {
    context.clearRect(0, 0, width, height);

    particles.forEach((particle, index) => {
      particle.phase += 0.008;

      particle.x += particle.vx;
      particle.y += particle.vy;

      if (particle.x < 0 || particle.x > width) particle.vx *= -1;
      if (particle.y < 0 || particle.y > height) particle.vy *= -1;

      const pulse = 0.65 + Math.sin(particle.phase) * 0.25;

      // Connections between nearby particles
      for (let j = index + 1; j < particles.length; j++) {
        const other = particles[j];
        const dx = particle.x - other.x;
        const dy = particle.y - other.y;
        const distance = Math.sqrt(dx * dx + dy * dy);

        if (distance < connectionDistance) {
          const opacity = (1 - distance / connectionDistance) * 0.22;

          context.beginPath();
          context.moveTo(particle.x, particle.y);
          context.lineTo(other.x, other.y);
          context.strokeStyle = `rgba(101, 169, 255, ${opacity})`;
          context.lineWidth = 0.7;
          context.stroke();
        }
      }

      // Particle glow
      context.beginPath();
      context.arc(particle.x, particle.y, particle.radius, 0, Math.PI * 2);
      context.fillStyle = `rgba(170, 205, 255, ${pulse})`;
      context.fill();

      // Gentle mouse interaction
      if (!isMobile) {
        const dx = particle.x - mouse.x;
        const dy = particle.y - mouse.y;
        const distance = Math.sqrt(dx * dx + dy * dy);

        if (distance < 110) {
          context.beginPath();
          context.moveTo(particle.x, particle.y);
          context.lineTo(mouse.x, mouse.y);
          context.strokeStyle = `rgba(244, 197, 106, ${(1 - distance / 110) * 0.45})`;
          context.stroke();
        }
      }
    });

    animationFrame = requestAnimationFrame(draw);
  }

  if (!isMobile) {
    visual.addEventListener('pointermove', (event) => {
      const rect = visual.getBoundingClientRect();
      mouse.x = event.clientX - rect.left;
      mouse.y = event.clientY - rect.top;
    });

    visual.addEventListener('pointerleave', () => {
      mouse.x = -1000;
      mouse.y = -1000;
    });
  }

  const visibilityObserver = new IntersectionObserver(([entry]) => {
    isVisible = entry.isIntersecting;

    if (isVisible && !document.hidden && !animationFrame) {
      draw();
    } else if (!isVisible && animationFrame) {
      cancelAnimationFrame(animationFrame);
      animationFrame = null;
    }
  });

  visibilityObserver.observe(visual);

  document.addEventListener('visibilitychange', () => {
    if (document.hidden && animationFrame) {
      cancelAnimationFrame(animationFrame);
      animationFrame = null;
    } else if (!document.hidden && isVisible && !animationFrame) {
      draw();
    }
  });

  resizeCanvas();

  window.addEventListener('resize', resizeCanvas, { passive: true });

  draw();
}

initConstellation();
