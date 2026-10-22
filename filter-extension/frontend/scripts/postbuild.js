import { renameSync } from "node:fs";
renameSync(new URL("../../backend/static/filter-ui/index.html", import.meta.url), new URL("../../backend/static/index.html", import.meta.url));
