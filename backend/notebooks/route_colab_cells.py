"""Notebook 02/03 cells for the trained LSTM -> variable-route GNN pipeline."""
from __future__ import annotations

import textwrap


def _cell(source: str) -> dict:
    text = textwrap.dedent(source).strip() + "\n"
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": text.splitlines(True)}


GNN_CELLS_V2 = [
    _cell("""
    %pip -q install pandas numpy scikit-learn matplotlib torch tensorflow
    """),
    _cell("""
    import hashlib, io, json, zipfile
    from pathlib import Path
    import numpy as np
    import pandas as pd
    import matplotlib.pyplot as plt
    import tensorflow as tf
    import torch
    from torch import nn
    from sklearn.metrics import mean_absolute_error, mean_squared_error

    SEED = 20260916
    torch.manual_seed(SEED); np.random.seed(SEED)
    DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    INPUT_STEPS, FORECAST_STEPS, STEP_MINUTES = 288, 96, 15
    STATION_CODES = ["TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO"]
    STATION_IDS = ["tc", "cd", "vn", "mt", "ct"]
    CODE_BY_ID = dict(zip(STATION_IDS, STATION_CODES))
    WORK = Path("/content/route_gnn_v2"); WORK.mkdir(exist_ok=True)
    UPLOADS = Path("/content/route_uploads"); UPLOADS.mkdir(exist_ok=True)
    try:
        from google.colab import files
        IN_COLAB = True
    except ImportError:
        IN_COLAB = False; files = None
    """),
    _cell("""
    # Upload outputs of Notebook 01 and route_config_assumed.json. You may upload
    # notebook02_inputs.zip; this cell extracts and identifies files by content.
    if IN_COLAB:
        for name, content in files.upload().items(): (UPLOADS / name).write_bytes(content)
    for package in list(UPLOADS.glob("*.zip")):
        try:
            with zipfile.ZipFile(package) as archive:
                # Accept either the prepared notebook bundle or the exact route
                # ZIP exported from the application configuration screen.
                if "route_config.json" in archive.namelist() or "route_config_assumed.json" in archive.namelist():
                    archive.extractall(UPLOADS)
        except zipfile.BadZipFile: pass

    def identify_bundle():
        for path in sorted(UPLOADS.rglob("*.npz")):
            try:
                with np.load(path, allow_pickle=False) as item:
                    required = {"levels", "observed", "means", "scales", "train_end", "validation_end"}
                    if required.issubset(item.files): return path
            except (OSError, ValueError): pass
    def identify_lstm_zip():
        for path in sorted(UPLOADS.rglob("*.zip")):
            try:
                with zipfile.ZipFile(path) as archive:
                    if "best_lstm_5stations.keras" in archive.namelist(): return path
            except zipfile.BadZipFile: pass
    def identify_route():
        for path in sorted(UPLOADS.rglob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8")); value = value.get("config", value)
                if isinstance(value, dict) and len(value.get("waypoints", [])) >= 2: return value
            except (OSError, ValueError): pass

    bundle_path, lstm_zip, route = identify_bundle(), identify_lstm_zip(), identify_route()
    if bundle_path is None or lstm_zip is None:
        raise FileNotFoundError("Upload lstm_data_bundle.npz and lstm_water_5station_v2.zip from Notebook 01.")
    if route is None: raise FileNotFoundError("Upload route_config_assumed.json or an application route export.")
    with np.load(bundle_path, allow_pickle=False) as bundle:
        levels, observed = bundle["levels"].astype(np.float32), bundle["observed"].astype(bool)
        timestamps = bundle["timestamps_utc_ns"].astype(np.int64)
        means, scales = bundle["means"].astype(np.float32), bundle["scales"].astype(np.float32)
        train_end, validation_end = int(bundle["train_end"]), int(bundle["validation_end"])
    assert levels.ndim == 2 and levels.shape[1] == 5 and 0 < train_end < validation_end < len(levels)
    extract = WORK / "lstm_artifact"; extract.mkdir(exist_ok=True)
    with zipfile.ZipFile(lstm_zip) as archive: archive.extractall(extract)
    scaler = json.loads((extract / "scaler.json").read_text(encoding="utf-8"))
    artifact_means = np.asarray([scaler["mean"][code] for code in STATION_CODES], np.float32)
    artifact_scales = np.asarray([scaler["scale"][code] for code in STATION_CODES], np.float32)
    if not np.allclose(means, artifact_means, atol=1e-5, rtol=1e-5) or not np.allclose(scales, artifact_scales, atol=1e-5, rtol=1e-5):
        raise ValueError("lstm_data_bundle.npz does not belong to this LSTM artifact; upload both outputs from the same Notebook 01 run.")
    lstm = tf.keras.models.load_model(extract / "best_lstm_5stations.keras")
    print({"bundle": bundle_path.name, "lstm": lstm_zip.name, "rows": len(levels), "route": route.get("name")})
    """),
    _cell("""
    # Build the graph from explicit route assumptions. These arrays are stored
    # with the model so the backend can reject a mismatched route configuration.
    waypoints = sorted(route["waypoints"], key=lambda item: float(item["chainage_m"]))
    step_m, total_length = float(route.get("sampling_step_m", 1000)), float(waypoints[-1]["chainage_m"])
    chainage = np.arange(0, total_length, step_m, dtype=np.float32)
    if not len(chainage) or abs(float(chainage[-1])-total_length) > 1e-5: chainage = np.r_[chainage, np.float32(total_length)]
    waypoint_x = np.asarray([float(item["chainage_m"]) for item in waypoints])
    def interp(key, default):
        values=[default if item.get(key) is None else item[key] for item in waypoints]
        return np.interp(chainage, waypoint_x, [float(value) for value in values]).astype(np.float32)
    lat, lon = interp("latitude", 0), interp("longitude", 0)
    depth, width = interp("depth_m", route.get("default_depth_m", 6)), interp("width_m", route.get("default_width_m", 500))
    reference = float(route.get("reference_level_m", 0))
    waypoint_bottom = [float(item["bottom_elevation_m"]) if item.get("bottom_elevation_m") is not None else reference-float(item["depth_m"] if item.get("depth_m") is not None else route.get("default_depth_m",6)) for item in waypoints]
    bottom = np.interp(chainage, waypoint_x, waypoint_bottom).astype(np.float32)
    slope = interp("bottom_slope_m_per_km", route.get("default_bottom_slope_m_per_km",0))
    station_chainage = {}
    for item in waypoints:
        code = item.get("station_code") or CODE_BY_ID.get(str(item.get("station_id", "")).lower())
        if code in STATION_CODES: station_chainage[code] = float(item["chainage_m"])
    if len(station_chainage) < 2: raise ValueError("Route requires at least two LSTM station anchors.")
    anchor = np.zeros(len(chainage), np.float32); anchor_indices = {}
    for code, value in station_chainage.items():
        index = int(np.argmin(abs(chainage-value))); anchor[index] = 1; anchor_indices[code] = index
    N = len(chainage); forward, reverse = np.arange(N-1), np.arange(1,N)
    edge_index = np.vstack([np.r_[forward,reverse], np.r_[reverse,forward]]).astype(np.int64)
    length, difference = np.diff(chainage), bottom[:-1]-bottom[1:]
    edge_attr_raw = np.column_stack([np.r_[length,length], np.r_[np.ones(N-1),-np.ones(N-1)], np.r_[difference,-difference], np.r_[difference/np.maximum(length/1000,1e-6),-difference/np.maximum(length/1000,1e-6)]]).astype(np.float32)
    static_raw = np.column_stack([lat,lon,chainage/1000,depth,width,slope,anchor]).astype(np.float32)
    static_mean, static_scale = static_raw.mean(0), np.maximum(static_raw.std(0), 1e-6)
    edge_mean, edge_scale = edge_attr_raw.mean(0), np.maximum(edge_attr_raw.std(0), 1e-6)
    static, edge_scaled = (static_raw-static_mean)/static_scale, (edge_attr_raw-edge_mean)/edge_scale
    print({"nodes": N, "directed_edges": edge_index.shape[1], "anchors": anchor_indices})
    """),
    _cell("""
    # Tanh GELU makes PyTorch training and the backend NumPy runtime reproducible.
    class MessageBlock(nn.Module):
        def __init__(self, hidden, edge_dim):
            super().__init__()
            self.message = nn.Sequential(nn.Linear(hidden+edge_dim,hidden),nn.GELU(approximate="tanh"),nn.Linear(hidden,hidden))
            self.update = nn.Sequential(nn.Linear(hidden*2,hidden),nn.GELU(approximate="tanh"),nn.LayerNorm(hidden))
        def forward(self,state,edge_index,edge_attr):
            source,target=edge_index
            messages=self.message(torch.cat([state[:,source],edge_attr.unsqueeze(0).expand(state.shape[0],-1,-1)],-1))
            aggregate=torch.zeros_like(state); aggregate.index_add_(1,target,messages)
            degree=torch.bincount(target,minlength=state.shape[1]).clamp_min(1).to(state.device).view(1,-1,1)
            return self.update(torch.cat([state,aggregate/degree],-1))
    class RouteGNN(nn.Module):
        def __init__(self, hidden=64):
            super().__init__()
            self.static_encoder=nn.Sequential(nn.Linear(7,hidden),nn.GELU(approximate="tanh"),nn.LayerNorm(hidden))
            self.dynamic_encoder=nn.Sequential(nn.Linear(3,hidden),nn.GELU(approximate="tanh"),nn.LayerNorm(hidden))
            self.blocks=nn.ModuleList([MessageBlock(hidden,4),MessageBlock(hidden,4)])
            self.head=nn.Sequential(nn.Linear(hidden,hidden//2),nn.GELU(approximate="tanh"),nn.Linear(hidden//2,1))
        def forward(self,dynamic,static,edge_index,edge_attr):
            batch,horizons,nodes,_=dynamic.shape
            static_state=self.static_encoder(static).view(1,1,nodes,-1)
            state=(self.dynamic_encoder(dynamic)+static_state).reshape(batch*horizons,nodes,-1)
            for block in self.blocks: state=block(state,edge_index,edge_attr)
            return self.head(state).squeeze(-1).reshape(batch,horizons,nodes)
    model=RouteGNN().to(DEVICE)
    edge_index_t=torch.from_numpy(edge_index).long().to(DEVICE)
    edge_attr_t=torch.from_numpy(edge_scaled).float().to(DEVICE)
    static_t=torch.from_numpy(static).float().to(DEVICE)
    """),
    _cell("""
    # Strict cross-stage chronological split. All GNN windows come from LSTM's
    # untouched test section, so GNN train/validation/test do not reuse data
    # used to fit or select the frozen LSTM checkpoint. Future water levels are
    # targets only, never GNN inputs.
    anchor_chainage=np.asarray([station_chainage.get(code,np.nan) for code in STATION_CODES],np.float32)
    known=np.isfinite(anchor_chainage); order=np.argsort(anchor_chainage[known])
    def spatial_expand(values):
        return np.stack([np.interp(chainage,anchor_chainage[known][order],row[known][order]) for row in values],0).astype(np.float32)
    def examples(start,end,stride):
        dynamic,targets,masks,starts=[],[],[],[]
        valid=[]
        for index in range(start,end-INPUT_STEPS-FORECAST_STEPS+1,stride):
            history=slice(index,index+INPUT_STEPS); future=slice(index+INPUT_STEPS,index+INPUT_STEPS+FORECAST_STEPS)
            if observed[history].mean()<.95 or observed[future].mean()<.98: continue
            if not np.isfinite(levels[history]).all() or not np.isfinite(levels[future]).all(): continue
            valid.append(index)
        if not valid: return np.empty((0,)),np.empty((0,)),np.empty((0,)),np.asarray([],np.int64)
        histories=np.stack([levels[index:index+INPUT_STEPS] for index in valid])
        forecasts=lstm.predict((histories-means)/scales,batch_size=128,verbose=0)*scales+means
        for index,forecast in zip(valid,forecasts):
            future=slice(index+INPUT_STEPS,index+INPUT_STEPS+FORECAST_STEPS)
            seed,target=spatial_expand(forecast),spatial_expand(levels[future])
            mask=np.broadcast_to(anchor[None],(FORECAST_STEPS,N)).copy()
            route_norm=np.broadcast_to(((chainage-chainage.min())/max(total_length,1))[None],seed.shape)
            dynamic.append(np.stack([seed,mask,route_norm],-1)); targets.append(target); masks.append(mask); starts.append(index)
        return np.asarray(dynamic,np.float32),np.asarray(targets,np.float32),np.asarray(masks,np.float32),np.asarray(starts,np.int64)
    lstm_test_start=validation_end
    gnn_train_end=lstm_test_start+int((len(levels)-lstm_test_start)*.60)
    gnn_validation_end=lstm_test_start+int((len(levels)-lstm_test_start)*.80)
    D_train,T_train,M_train,S_train=examples(lstm_test_start,gnn_train_end,24)
    D_val,T_val,M_val,S_val=examples(gnn_train_end,gnn_validation_end,96)
    D_test,T_test,M_test,S_test=examples(gnn_validation_end,len(levels),96)
    if min(len(D_train),len(D_val),len(D_test))==0: raise ValueError("A chronological GNN split is empty; inspect data coverage.")
    assert S_train.min()>=lstm_test_start and S_train.max()+INPUT_STEPS+FORECAST_STEPS<=gnn_train_end
    assert S_val.min()>=gnn_train_end and S_val.max()+INPUT_STEPS+FORECAST_STEPS<=gnn_validation_end and S_test.min()>=gnn_validation_end
    split_audit={"policy":"frozen LSTM forecasts; all GNN splits are inside the LSTM untouched test period","lstm_train_end":train_end,"lstm_validation_end":validation_end,"gnn_train":[int(S_train.min()),int(S_train.max())],"gnn_validation":[int(S_val.min()),int(S_val.max())],"gnn_test":[int(S_test.min()),int(S_test.max())],"future_water_used_as_gnn_input":False}
    print({"train":D_train.shape,"validation":D_val.shape,"test":D_test.shape,"audit":split_audit})
    """),
    _cell("""
    train_data=torch.utils.data.TensorDataset(torch.from_numpy(D_train),torch.from_numpy(T_train),torch.from_numpy(M_train))
    val_data=torch.utils.data.TensorDataset(torch.from_numpy(D_val),torch.from_numpy(T_val),torch.from_numpy(M_val))
    train_loader=torch.utils.data.DataLoader(train_data,batch_size=8,shuffle=True)
    val_loader=torch.utils.data.DataLoader(val_data,batch_size=8,shuffle=False)
    optimizer=torch.optim.AdamW(model.parameters(),lr=5e-4,weight_decay=5e-4)
    best_state,best_val,patience,history_rows=None,float("inf"),0,[]
    for epoch in range(60):
        model.train(); train_losses=[]
        for dynamic,target,mask in train_loader:
            dynamic,target,mask=dynamic.to(DEVICE),target.to(DEVICE),mask.to(DEVICE)
            prediction=model(dynamic,static_t,edge_index_t,edge_attr_t)
            loss=((prediction-target).abs()*(.25+4.75*mask)).mean()+.03*(prediction[:,:,1:]-prediction[:,:,:-1]).abs().mean()
            optimizer.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),1); optimizer.step(); train_losses.append(float(loss.detach().cpu()))
        model.eval(); val_losses=[]
        with torch.no_grad():
            for dynamic,target,mask in val_loader:
                prediction=model(dynamic.to(DEVICE),static_t,edge_index_t,edge_attr_t)
                val_losses.append(float(((prediction-target.to(DEVICE)).abs()*(.25+4.75*mask.to(DEVICE))).mean().cpu()))
        train_loss,val_loss=float(np.mean(train_losses)),float(np.mean(val_losses)); history_rows.append({"epoch":epoch+1,"train_loss":train_loss,"validation_loss":val_loss})
        if val_loss<best_val-1e-4:
            best_val,patience=val_loss,0; best_state={key:value.detach().cpu().clone() for key,value in model.state_dict().items()}
        else: patience+=1
        if epoch%5==0: print(f"epoch={epoch+1:03d} train={train_loss:.4f} validation={val_loss:.4f}")
        if patience>=10: break
    if best_state is None: raise RuntimeError("Training did not produce a checkpoint")
    model.load_state_dict(best_state)
    """),
    _cell("""
    model.eval()
    with torch.no_grad():
        pred_val=model(torch.from_numpy(D_val).to(DEVICE),static_t,edge_index_t,edge_attr_t).cpu().numpy()
        pred_test=model(torch.from_numpy(D_test).to(DEVICE),static_t,edge_index_t,edge_attr_t).cpu().numpy()
    anchor_list=sorted(anchor_indices.values())
    def evaluate(prediction,target):
        anchor_true,anchor_pred=target[:,:,anchor_list].reshape(-1),prediction[:,:,anchor_list].reshape(-1)
        return {"anchor_mae_m":float(mean_absolute_error(anchor_true,anchor_pred)),"anchor_rmse_m":float(mean_squared_error(anchor_true,anchor_pred)**.5),"route_pseudo_mae_m":float(mean_absolute_error(target.reshape(-1),prediction.reshape(-1))),"route_pseudo_rmse_m":float(mean_squared_error(target.reshape(-1),prediction.reshape(-1))**.5),"sample_windows":int(len(target))}
    metrics={"validation":evaluate(pred_val,T_val),"test":evaluate(pred_test,T_test),"best_validation_weighted_mae":best_val}
    print(json.dumps(metrics,indent=2))
    plt.figure(figsize=(12,4)); plt.plot(chainage/1000,pred_test[0,0],label="GNN"); plt.plot(chainage/1000,T_test[0,0],label="pseudo-target",alpha=.7); plt.scatter(chainage[anchor_list]/1000,T_test[0,0,anchor_list],label="anchors"); plt.xlabel("Chainage (km)"); plt.ylabel("Water level (m)"); plt.grid(); plt.legend(); plt.show()

    def npz_bytes(**arrays):
        buffer=io.BytesIO(); np.savez_compressed(buffer,**arrays); return buffer.getvalue()
    payloads={
        "route_config.json":json.dumps(route,ensure_ascii=False,indent=2).encode(),
        "route_gnn_weights.npz":npz_bytes(**{key:value.detach().cpu().numpy().astype(np.float32) for key,value in model.state_dict().items()}),
        "route_graph.npz":npz_bytes(chainage_m=chainage.astype(np.float32),static_raw=static_raw.astype(np.float32),edge_index=edge_index.astype(np.int64),edge_attr_raw=edge_attr_raw.astype(np.float32),anchor_mask=anchor.astype(np.float32)),
        "route_scalers.json":json.dumps({"static_mean":static_mean.tolist(),"static_scale":static_scale.tolist(),"edge_mean":edge_mean.tolist(),"edge_scale":edge_scale.tolist()},indent=2).encode(),
        "metrics.json":json.dumps(metrics,indent=2).encode(),
        "metrics.csv":pd.DataFrame([{"split":name,**metrics[name]} for name in ("validation","test")]).to_csv(index=False).encode(),
        "training_history.csv":pd.DataFrame(history_rows).to_csv(index=False).encode(),
        "split_audit.json":json.dumps(split_audit,indent=2).encode(),
    }
    manifest={"schema_version":"route-gnn-v2","artifact_format":"route-gnn-numpy-v2","engine":"route_gnn_v2","version":"2.0.0","dataset_version":str(route.get("data_version","water-level-only-v1")),"input_window_steps":INPUT_STEPS,"forecast_horizon_steps":FORECAST_STEPS,"time_step_minutes":STEP_MINUTES,"node_count":N,"edge_count":int(edge_index.shape[1]),"sampling_step_m":step_m,"station_codes":STATION_CODES,"architecture":{"static_dim":7,"dynamic_dim":3,"edge_dim":4,"hidden":64,"message_blocks":2,"gelu_approximation":"tanh"},"input_shape":[FORECAST_STEPS,N,3],"output_shape":[FORECAST_STEPS,N],"target_note":"Station anchors plus low-weight spatial interpolation pseudo-targets","lstm_dependency":"lstm_water_5station_v2.zip","split_policy":split_audit,"member_sha256":{name:hashlib.sha256(value).hexdigest() for name,value in payloads.items()}}
    artifact=WORK/"route_gnn_v2.zip"
    with zipfile.ZipFile(artifact,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2))
        for name,value in payloads.items(): archive.writestr(name,value)
    print("Created:",artifact)
    if IN_COLAB: files.download(str(artifact))
    """),
]


PIPELINE_CELLS_V2 = [
    _cell("""
    %pip -q install tensorflow pandas numpy matplotlib torch
    """),
    _cell("""
    import io, json, math, zipfile
    from pathlib import Path
    import numpy as np
    import pandas as pd
    import matplotlib.pyplot as plt
    import tensorflow as tf
    import torch
    from torch import nn

    WORK=Path("/content/pipeline_route_gnn"); WORK.mkdir(exist_ok=True)
    try:
        from google.colab import files
        IN_COLAB=True
        for name,content in files.upload().items(): (WORK/name).write_bytes(content)
    except ImportError:
        IN_COLAB=False; files=None
    def bundle_file():
        for path in sorted(WORK.rglob("*.npz")):
            try:
                with np.load(path,allow_pickle=False) as data:
                    if {"levels","observed","means","scales","timestamps_utc_ns"}.issubset(data.files): return path
            except (OSError,ValueError): pass
    def model_zip(member):
        for path in sorted(WORK.rglob("*.zip")):
            try:
                with zipfile.ZipFile(path) as archive:
                    if member in archive.namelist(): return path
            except zipfile.BadZipFile: pass
    bundle_path=bundle_file(); lstm_zip=model_zip("best_lstm_5stations.keras"); gnn_zip=model_zip("route_gnn_weights.npz")
    if not bundle_path or not lstm_zip or not gnn_zip:
        raise FileNotFoundError("Upload lstm_data_bundle.npz, lstm_water_5station_v2.zip and route_gnn_v2.zip.")
    with np.load(bundle_path,allow_pickle=False) as bundle:
        levels,observed=bundle["levels"].astype(np.float32),bundle["observed"].astype(bool)
        means,scales=bundle["means"].astype(np.float32),bundle["scales"].astype(np.float32)
        raw_timestamps=bundle["timestamps_utc_ns"].astype(np.int64)
        timestamp_unit="ns" if np.nanmedian(np.abs(raw_timestamps))>1e17 else "us"
        timestamps=pd.to_datetime(raw_timestamps,unit=timestamp_unit,utc=True)
    """),
    _cell("""
    # Load the portable GNN weights. No pickle/PT checkpoint is used.
    lstm_dir=WORK/"lstm"; lstm_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(lstm_zip) as archive: archive.extractall(lstm_dir)
    lstm=tf.keras.models.load_model(lstm_dir/"best_lstm_5stations.keras")
    with zipfile.ZipFile(gnn_zip) as archive:
        manifest=json.loads(archive.read("manifest.json")); route=json.loads(archive.read("route_config.json")); metrics=json.loads(archive.read("metrics.json")); scalers=json.loads(archive.read("route_scalers.json"))
        with np.load(io.BytesIO(archive.read("route_graph.npz")),allow_pickle=False) as graph:
            chainage=graph["chainage_m"].astype(np.float32); static_raw=graph["static_raw"].astype(np.float32); edge_index_np=graph["edge_index"].astype(np.int64); edge_raw=graph["edge_attr_raw"].astype(np.float32); anchor=graph["anchor_mask"].astype(np.float32)
        with np.load(io.BytesIO(archive.read("route_gnn_weights.npz")),allow_pickle=False) as packed:
            weights={key:packed[key].astype(np.float32) for key in packed.files}
    static=(static_raw-np.asarray(scalers["static_mean"],np.float32))/np.asarray(scalers["static_scale"],np.float32)
    edge=(edge_raw-np.asarray(scalers["edge_mean"],np.float32))/np.asarray(scalers["edge_scale"],np.float32)

    class MessageBlock(nn.Module):
        def __init__(self,hidden=64):
            super().__init__(); self.message=nn.Sequential(nn.Linear(hidden+4,hidden),nn.GELU(approximate="tanh"),nn.Linear(hidden,hidden)); self.update=nn.Sequential(nn.Linear(hidden*2,hidden),nn.GELU(approximate="tanh"),nn.LayerNorm(hidden))
        def forward(self,state,edge_index,edge_attr):
            source,target=edge_index; messages=self.message(torch.cat([state[:,source],edge_attr.unsqueeze(0).expand(state.shape[0],-1,-1)],-1)); aggregate=torch.zeros_like(state); aggregate.index_add_(1,target,messages); degree=torch.bincount(target,minlength=state.shape[1]).clamp_min(1).view(1,-1,1); return self.update(torch.cat([state,aggregate/degree],-1))
    class RouteGNN(nn.Module):
        def __init__(self,hidden=64):
            super().__init__(); self.static_encoder=nn.Sequential(nn.Linear(7,hidden),nn.GELU(approximate="tanh"),nn.LayerNorm(hidden)); self.dynamic_encoder=nn.Sequential(nn.Linear(3,hidden),nn.GELU(approximate="tanh"),nn.LayerNorm(hidden)); self.blocks=nn.ModuleList([MessageBlock(hidden),MessageBlock(hidden)]); self.head=nn.Sequential(nn.Linear(hidden,32),nn.GELU(approximate="tanh"),nn.Linear(32,1))
        def forward(self,dynamic,static,edge_index,edge_attr):
            batch,horizons,nodes,_=dynamic.shape
            fixed=self.static_encoder(static).view(1,1,nodes,-1)
            state=(self.dynamic_encoder(dynamic)+fixed).reshape(batch*horizons,nodes,-1)
            for block in self.blocks: state=block(state,edge_index,edge_attr)
            return self.head(state).squeeze(-1).reshape(batch,horizons,nodes)
    gnn=RouteGNN(); gnn.load_state_dict({key:torch.from_numpy(value) for key,value in weights.items()},strict=True); gnn.eval()
    edge_index=torch.from_numpy(edge_index_np).long(); edge_attr=torch.from_numpy(edge).float()
    """),
    _cell("""
    # Complete LSTM -> route GNN forecast from the latest synchronized 72 hours.
    INPUT_STEPS,H,N=288,int(manifest["forecast_horizon_steps"]),len(chainage)
    history=levels[-INPUT_STEPS:]
    if history.shape!=(INPUT_STEPS,5) or not np.isfinite(history).all(): raise ValueError("Latest 72-hour LSTM input is incomplete.")
    lstm_prediction=lstm.predict(((history-means)/scales)[None],verbose=0)[0]*scales+means
    station_codes=["TAN_CHAU","CHAU_DOC","VAM_NAO","MY_THUAN","CAN_THO"]; code_by_id=dict(zip(["tc","cd","vn","mt","ct"],station_codes))
    known=[]
    for waypoint in route["waypoints"]:
        code=waypoint.get("station_code") or code_by_id.get(str(waypoint.get("station_id","")).lower())
        if code in station_codes: known.append((float(waypoint["chainage_m"]),station_codes.index(code)))
    known.sort()
    if len(known)<2: raise ValueError("GNN route contains fewer than two LSTM anchors.")
    known_chainage=np.asarray([item[0] for item in known],np.float32); known_columns=[item[1] for item in known]
    seed=np.stack([np.interp(chainage,known_chainage,row[known_columns]) for row in lstm_prediction],0).astype(np.float32)
    mask=np.broadcast_to(anchor[None],(H,N)); route_norm=np.broadcast_to(((chainage-chainage.min())/max(float(chainage.max()-chainage.min()),1))[None],(H,N))
    dynamic=np.stack([seed,mask,route_norm],-1)[None].astype(np.float32)
    with torch.no_grad(): route_prediction=gnn(torch.from_numpy(dynamic),torch.from_numpy(static).float(),edge_index,edge_attr).numpy()[0]
    print({"lstm_forecast":lstm_prediction.shape,"route_forecast":route_prediction.shape,"test_metrics":metrics["test"]})
    """),
    _cell("""
    # Rank complete journeys with the lower 95% route level, including configured
    # route-parameter uncertainty. Edit vessel values for the research scenario.
    vessel={"name":"Research vessel","draft_m":float(route.get("vessel_draft_m",2.5)),"under_keel_clearance_m":float(route.get("under_keel_clearance_m",.3)),"speed_kmh":float(route.get("vessel_speed_kmh",15))}
    waypoints=sorted(route["waypoints"],key=lambda item:float(item["chainage_m"])); waypoint_x=np.asarray([float(item["chainage_m"]) for item in waypoints]); reference=float(route.get("reference_level_m",0))
    waypoint_bottom=[float(item["bottom_elevation_m"]) if item.get("bottom_elevation_m") is not None else reference-float(item["depth_m"] if item.get("depth_m") is not None else route.get("default_depth_m",6)) for item in waypoints]
    bottom=np.interp(chainage,waypoint_x,waypoint_bottom).astype(np.float32)
    assumption_width=float(route.get("uncertainty_m",.5)); model_width=1.96*float(metrics["test"]["anchor_rmse_m"]); total_width=math.sqrt(model_width**2+assumption_width**2)
    lower=route_prediction-total_width
    travel_steps=np.rint((chainage/1000)/vessel["speed_kmh"]*4).astype(int)
    forecast_start=timestamps[-1]+pd.Timedelta(minutes=15); candidates=[]
    for departure in range(0,H-int(travel_steps.max())):
        arrival=departure+travel_steps; margin=lower[arrival,np.arange(N)]-bottom-vessel["draft_m"]-vessel["under_keel_clearance_m"]; bottleneck=int(np.argmin(margin))
        candidates.append({"departure_step":departure,"departure_at":(forecast_start+pd.Timedelta(minutes=departure*15)).isoformat(),"eta_at":(forecast_start+pd.Timedelta(minutes=int(arrival[-1])*15)).isoformat(),"feasible":bool(margin.min()>=0),"minimum_safety_margin_m":float(margin.min()),"bottleneck_chainage_m":float(chainage[bottleneck])})
    ranking=pd.DataFrame(candidates).sort_values(["feasible","minimum_safety_margin_m","departure_step"],ascending=[False,False,True]); display(ranking.head(10))
    best=ranking.iloc[0].to_dict(); departure=int(best["departure_step"]); arrival=departure+travel_steps
    mean_at_arrival=route_prediction[arrival,np.arange(N)]; lower_at_arrival=lower[arrival,np.arange(N)]; margin=lower_at_arrival-bottom-vessel["draft_m"]-vessel["under_keel_clearance_m"]
    profile=pd.DataFrame({"chainage_m":chainage,"latitude":static_raw[:,0],"longitude":static_raw[:,1],"bottom_elevation_m":bottom,"predicted_level_m":mean_at_arrival,"lower_95_level_m":lower_at_arrival,"safety_margin_m":margin,"is_station_anchor":anchor.astype(bool)})
    report={"status":"feasible" if bool(best["feasible"]) else "rejected","method":"lstm_5station_to_route_gnn_v2","selected_departure":best,"vessel":vessel,"uncertainty":{"gnn_95_width_m":model_width,"route_assumption_width_m":assumption_width,"combined_width_m":total_width,"decision_uses":"lower_95_bound"},"test_metrics":metrics["test"],"model_manifest":manifest,"limitations":["Intermediate route units use interpolation pseudo-targets.","Assumed depth, width and bed elevation require field survey before operational use."]}
    profile.to_csv(WORK/"journey_route_profile.csv",index=False); ranking.to_csv(WORK/"journey_candidates.csv",index=False); (WORK/"journey_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    plt.figure(figsize=(13,4)); plt.plot(chainage/1000,margin); plt.axhline(0,color="red",linestyle="--"); plt.xlabel("Chainage (km)"); plt.ylabel("Lower-bound safety margin (m)"); plt.grid(); plt.tight_layout(); plt.savefig(WORK/"journey_safety_margin.png",dpi=180); plt.show()
    package=WORK/"journey_report_bundle.zip"
    with zipfile.ZipFile(package,"w",zipfile.ZIP_DEFLATED) as archive:
        for name in ("journey_report.json","journey_route_profile.csv","journey_candidates.csv","journey_safety_margin.png"): archive.write(WORK/name,name)
    print(json.dumps({"status":report["status"],"selected_departure":best,"report_bundle":str(package)},ensure_ascii=False,indent=2,default=str))
    if IN_COLAB: files.download(str(package))
    """),
]
