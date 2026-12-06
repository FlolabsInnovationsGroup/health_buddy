# Frontend

## `prototype/`

FloHealth Buddy (Health Flo Desktop v2) front-end prototype: Wellness, Coach and Athlete views, Anatomy View (3D muscle model), Athlete portal and Endurance tracking.

It is a React app with no build step and no backend connection. All data is sample data or browser `localStorage`. Run it with:

    cd frontend/prototype
    python3 -m http.server 8000

then open http://localhost:8000/. See [`prototype/README.md`](prototype/README.md) for the structure, what is mocked, known issues and licences (the 3D model is CC BY-SA 4.0).

The prototype is the design and behaviour reference for the production web client. The production client will live in `src/` and `tests/` as described in the repository README, and will talk to the backend through its APIs.
