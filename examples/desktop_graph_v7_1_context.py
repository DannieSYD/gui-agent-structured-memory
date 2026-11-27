"""Bounded v7.1 projection, with explicit routing and finishing obligations."""
from examples.desktop_graph_v7_context import GraphWorkingContext as PreviousContext
from examples.desktop_task_graph_v7_1 import exit_readiness


class GraphWorkingContext(PreviousContext):
    def view(self):
        view = super().view()
        view['finish_readiness'] = exit_readiness(self.store)
        for item in view['goal_frontier']:
            node = self.store.nodes[item['id']]
            item['scope'] = sorted({s for r in node['requirements'] for s in r['scope']})
            item['source_requirements'] = list(node['source_requirements'])
        view['routing_contract'] = 'Every call explicitly names node. Application tabs do not change operation ownership.'
        return view
