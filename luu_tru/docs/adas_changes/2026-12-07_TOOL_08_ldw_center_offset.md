# LDW centre offset

Compare paired observed lane models at their common last supported row in the lower quarter of ROI. Signed normalized offset e=(0.5-(xL+xR)/2)/(xR-xL); negative is vehicle left, positive right. Provisional threshold |e| >= 0.10 of observed lane width; retain existing near-centre single-boundary rule and 3-frame/120ms confirmation, 320ms freshness. UI displays signed offset when available. No physical clearance or motion command inferred. Camera alignment and threshold require stationary track validation; no firmware changes. Four unit tests added.
