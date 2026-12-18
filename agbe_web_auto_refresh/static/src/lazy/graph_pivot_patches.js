// Graph and Pivot views live in the lazy bundle (web.assets_backend_lazy) in
// Odoo 19, so their patches must be loaded with that bundle too: importing
// them from web.assets_backend breaks the whole module at page load.
import { patch } from "@web/core/utils/patch";
import { GraphController } from "@web/views/graph/graph_controller";
import { PivotController } from "@web/views/pivot/pivot_controller";
import { useAutoRefresh } from "@agbe_web_auto_refresh/auto_refresh_service";

/**
 * Graph: re-run the current search. The model rebuilds from the search params
 * plus its own state, which keeps the graph type, measure and grouping.
 */
patch(GraphController.prototype, {
    setup() {
        super.setup(...arguments);
        useAutoRefresh({
            canRefresh() {
                return true;
            },
            refresh() {
                this.env.searchModel?.search();
            },
        });
    },
});

/**
 * Pivot: reload in place with the current metadata (same as the core
 * "Expand all" action, but keeping folded groups folded). A new search would
 * reset measures/column groupings chosen by the user to the action defaults.
 */
patch(PivotController.prototype, {
    setup() {
        super.setup(...arguments);
        useAutoRefresh({
            canRefresh() {
                return true;
            },
            async refresh() {
                const model = this.model;
                if (model.useSampleModel) {
                    this.env.searchModel?.search();
                    return;
                }
                await model._loadData({ metaData: model.metaData, data: model.data });
                model.notify();
            },
        });
    },
});
