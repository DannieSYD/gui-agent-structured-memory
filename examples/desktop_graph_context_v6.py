"""Working view with program-derived remaining obligations and execution frontier."""
from examples.desktop_graph_context import GraphWorkingContext as PriorContext, graph_view


class GraphWorkingContext(PriorContext):
    def environment_note(self):
        return 'Open graph findings and remaining obligations are authoritative and unresolved. Protocol receipts never certify goals.'

    def view(self):
        self.store.reconcile()
        view=graph_view(self.store)
        for key,node in view['active_nodes'].items():
            node['remaining_obligations']=self.store.remaining_obligations(key)
            node['evidence_recovery']=self.store.nodes[key].get('evidence_recovery',[])
        view['execution_frontier']=self.store.ready_frontier()
        view['next_required_decision']={
            'active_goal':self.store.focus,'next_plan':self.store.nodes[self.store.focus]['plan'],
            'goal_results_awaiting_semantic_review':[{'node_id':k,'record_id':n['pending_io']}for k,n in self.store.nodes.items()if n['pending_io']],
            'rule':'Inspect remaining obligations; do not reverify a retained supported requirement just to update its parent aggregate.'}
        limit=self.store.maximum_primary_requests
        view['budget']={'maximum_primary_requests':limit,'current_request':self.store.last_model_request,
                        'requests_remaining_after_this':max(0,limit-self.store.last_model_request)if limit is not None else None}
        return view
