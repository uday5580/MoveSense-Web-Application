(() => {
  let motionQueue = [];
  let sampleTimer = null;
  let geoWatchId = null;
  let liveMapWatchId = null;
  let sending = false;
  let pendingRequest = Promise.resolve();

  async function post(path, body) {
    const response = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.detail || 'The sensor request failed.');
    }
    return result;
  }

  async function reportError(error) {
    const message = error instanceof Error ? error.message : String(error);
    try {
      await post('/api/sensor/error', { message });
    } catch (reportingError) {
      console.error('Could not report sensor error:', reportingError);
    }
  }

  async function reportGpsStatus(message) {
    try {
      await post('/api/sensor/gps-status', { message });
    } catch (err) {
      console.error('GPS status update failed:', err);
    }
  }

  function onMotion(event) {
    const linearAcceleration = event.acceleration;
    const hasLinearAcceleration = linearAcceleration
      && Number.isFinite(linearAcceleration.x)
      && Number.isFinite(linearAcceleration.y)
      && Number.isFinite(linearAcceleration.z);
    const acceleration = hasLinearAcceleration
      ? linearAcceleration
      : event.accelerationIncludingGravity || {};
    const rotation = event.rotationRate || {};
    motionQueue.push({
      x: Number.isFinite(acceleration.x) ? acceleration.x : 0,
      y: Number.isFinite(acceleration.y) ? acceleration.y : 0,
      z: Number.isFinite(acceleration.z) ? acceleration.z : 0,
      includes_gravity: !hasLinearAcceleration,
      alpha: Number.isFinite(rotation.alpha) ? rotation.alpha : 0,
      beta: Number.isFinite(rotation.beta) ? rotation.beta : 0,
      gamma: Number.isFinite(rotation.gamma) ? rotation.gamma : 0,
      timestamp: performance.now() / 1000,
    });
    if (motionQueue.length > 100) {
      motionQueue = motionQueue.slice(-100);
    }
  }

  function onLocation(position) {
    const coords = position && position.coords;
    if (!coords || !Number.isFinite(coords.latitude) || !Number.isFinite(coords.longitude)) {
      return;
    }
    void post('/api/sensor/location', {
      lat: coords.latitude,
      lon: coords.longitude,
      accuracy: Number.isFinite(coords.accuracy) ? coords.accuracy : null,
      speed: Number.isFinite(coords.speed) && coords.speed >= 0 ? coords.speed : null,
      timestamp: performance.now() / 1000,
    }).catch(error => {
      void reportGpsStatus(`GPS location update failed: ${error.message}`);
    });
  }

  function onLocationError(error) {
    if (!error) return;
    const msg = error.code === 1
      ? 'GPS permission denied'
      : error.code === 2
        ? 'GPS signal unavailable'
        : 'GPS timeout';
    void reportGpsStatus(msg);
  }

  async function flushMotionQueue() {
    if (!motionQueue.length || sending) return;
    sending = true;
    const batch = motionQueue.splice(0, 60);
    pendingRequest = post('/api/sensor/samples', { samples: batch })
      .catch(reportError)
      .finally(() => { sending = false; });
    await pendingRequest;
  }

  function startGeolocationWatch() {
    if (!('geolocation' in navigator)) {
      void reportGpsStatus('GPS unsupported in this browser');
      return;
    }
    try {
      geoWatchId = navigator.geolocation.watchPosition(onLocation, onLocationError, {
        enableHighAccuracy: true,
        maximumAge: 2000,
        timeout: 10000,
      });
    } catch (err) {
      void reportGpsStatus(`GPS unavailable: ${err.message}`);
    }
  }

  async function getCurrentPosition(timeoutMs = 3000) {
    if (!('geolocation' in navigator)) {
      void reportGpsStatus('GPS unsupported in this browser');
      return null;
    }
    return new Promise(resolve => {
      let settled = false;
      const timer = window.setTimeout(() => {
        if (!settled) {
          settled = true;
          void reportGpsStatus('GPS timeout');
          resolve(null);
        }
      }, timeoutMs);
      navigator.geolocation.getCurrentPosition(
        pos => {
          if (settled) return;
          settled = true;
          window.clearTimeout(timer);
          resolve({
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
            accuracy: pos.coords.accuracy,
          });
        },
        error => {
          if (settled) return;
          settled = true;
          window.clearTimeout(timer);
          onLocationError(error);
          resolve(null);
        },
        { enableHighAccuracy: true, maximumAge: 5000, timeout: timeoutMs },
      );
    });
  }

  async function start() {
    try {
      if (!('DeviceMotionEvent' in window)) {
        throw new Error('This browser does not provide device motion sensors.');
      }
      if (typeof DeviceMotionEvent.requestPermission === 'function') {
        const permission = await DeviceMotionEvent.requestPermission();
        if (permission !== 'granted') {
          throw new Error('Motion sensor permission was not granted.');
        }
      }
      await post('/api/sensor/start', {});
      motionQueue = [];
      window.addEventListener('devicemotion', onMotion);
      sampleTimer = window.setInterval(flushMotionQueue, 180);
      startGeolocationWatch();
    } catch (error) {
      await reportError(error);
    }
  }

  async function stop() {
    if (sampleTimer !== null) {
      window.clearInterval(sampleTimer);
      sampleTimer = null;
    }
    if (geoWatchId !== null && 'geolocation' in navigator) {
      navigator.geolocation.clearWatch(geoWatchId);
      geoWatchId = null;
    }
    window.removeEventListener('devicemotion', onMotion);
    await pendingRequest;
    if (motionQueue.length) {
      await flushMotionQueue();
    }
    await post('/api/sensor/stop', {});
  }

  function startLiveMapWatch() {
    if (!('geolocation' in navigator)) {
      void reportGpsStatus('GPS unsupported in this browser');
      return false;
    }
    if (liveMapWatchId !== null) {
      return true;
    }
    try {
      liveMapWatchId = navigator.geolocation.watchPosition(
        position => {
          const coords = position && position.coords;
          if (!coords || !Number.isFinite(coords.latitude) || !Number.isFinite(coords.longitude)) {
            return;
          }
          void post('/api/sensor/live-location', {
            lat: coords.latitude,
            lon: coords.longitude,
            accuracy: Number.isFinite(coords.accuracy) ? coords.accuracy : null,
            speed: Number.isFinite(coords.speed) && coords.speed >= 0 ? coords.speed : null,
            timestamp: performance.now() / 1000,
          }).catch(error => {
            void reportGpsStatus(`Live location update failed: ${error.message}`);
          });
        },
        error => {
          if (liveMapWatchId !== null) {
            navigator.geolocation.clearWatch(liveMapWatchId);
            liveMapWatchId = null;
          }
          onLocationError(error);
        },
        { enableHighAccuracy: true, maximumAge: 2000, timeout: 10000 },
      );
      return true;
    } catch (err) {
      void reportGpsStatus(`GPS unavailable: ${err.message}`);
      return false;
    }
  }

  function stopLiveMapWatch() {
    if (liveMapWatchId !== null && 'geolocation' in navigator) {
      navigator.geolocation.clearWatch(liveMapWatchId);
      liveMapWatchId = null;
    }
  }

  window.MoveSenseSensors = {
    start,
    stop,
    getCurrentPosition,
    startLiveMapWatch,
    stopLiveMapWatch,
  };
  document.addEventListener('click', event => {
    if (event.target instanceof Element && event.target.closest('#movesense-start')) {
      void start();
    }
  });
})();
