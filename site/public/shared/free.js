/* free.js: a worker of wall.js. It waits in the queue of the graphics card in place of the page and says when its turn has
   come: then the card is free, and the layer of the page is made at once. */
try { new OffscreenCanvas(1, 1).getContext('webgl2'); } catch (e) { /* no layer in a worker: the page asks itself */ }
postMessage(0);
