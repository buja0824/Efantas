/* Curated UI labels only: never annotate user requests, model values or LLM replies. */
(function (root) {
  'use strict';
  // Stable term IDs and English defaults; bilingual aliases come from locale data.
  const definitions = [
    ["required","Required for this request","Needed to run your current request.","A feature can be optional for the app but required by this plan. Prepare it, then review the request and rebuild the plan.",["analysis.prepare.required"]],
    ["optional","Optional setup|Optional item","Setup needed only when you use that feature.","You can skip it for other requests. If the current plan marks it required, prepare it before this analysis.",[]],
    ["preparation","Analysis preparation","Check the models and software needed for analysis.","Prepare required items first. A ready status describes files and software; review the plan for request support. It does not guarantee accuracy.",["route.preparation.title"]],
    ["models","Analysis models","Find and register additional models for common analysis.","This list is separate from device-search models. Finding or registering a model does not start an analysis.",["route.task-models.title"]],
    ["interpretation","Review interpretation","Review the objects and conditions interpreted from your request.","Check for changed or unsupported conditions. Confirm them before creating a plan; this does not start analysis.",["analysis.step.confirm"]],
    ["plan_review","Review plan|Execution plan","Review the input, models and blocks used for analysis.","Check required setup and supported conditions. Approving a plan and starting analysis are separate actions.",["analysis.step.plan"]],
    ["plan_revision","Plan version|plan version|Plan revision|plan revision","A version of a plan with fixed models and execution settings.","Review a new plan after changing models or parameters. Approval of an earlier version does not approve the new one.",[]],
    ["preview","Local preview|local preview","A camera or screen scene previewed on this PC.","Preview alone does not send frames to the server. After sending starts, distinguish this preview from the scene actually received by the server.",[]],
    ["sending","Scene sending|Sending frames","Send the selected scenes to the connected analysis server.","A remote server receives them on its device. Check for sensitive information and consent before sending. Stopping capture and stopping analysis are separate.",[]],
    ["ocr","OCR|Text reading","Read text visible in a photo or video.","OCR models and software are required. Blurred or hidden text may remain unreadable; finding a plate and reading its text are separate steps.",["analysis.prepare.item.ocr"]],
    ["capture_rate","Frames per second","How many scenes this PC captures per second.","Choose 1–10 frames. Higher rates may increase traffic and processing load. This is separate from the server’s analysis speed.",["capture.fps"]],
    ["capture_buffer","Recent-scene buffer","How long recent scenes are kept for taking a clip.","Choose 2–60 seconds. A longer buffer may use more server memory. This is separate from previewing alone.",["capture.buffer"]],
    ["block","Block|Layer block|Analysis block","A step in analysis, such as reading input, finding targets, or reading text.","Arrows show how inputs and results pass between blocks. Viewing or selecting a block does not run it.",["analysis.plan.block"]],
    ["inference","Inference","Using a prepared model to calculate a result from an input.","This differs from downloading a model. Input size, model, and device affect speed and memory use.",[]],
    ["cv","CV|Computer vision","Technology that finds objects and visual features in images or video.","Detection, attribute checks, and text reading may need different models. One model does not support every request.",[]],
    ["sllm","sLLM|Small language model","A smaller language model intended to use fewer computing resources.","Memory needs and supported tasks vary by model. A small model still needs its model file and runtime.",[]],
    ["llm","LLM|Large language model","A language model that reads text, produces answers, or turns a request into analysis conditions.","It uses the configured external API or local model. An answer or recommendation alone does not install a model or start analysis.",[]],
    ["local_llm","Local LLM|Local model on server","A language model running on the connected server.","If the server is on another device, the model runs there. Preparing a model and choosing it for chat or request interpretation are separate steps.",["analysis.llm.local","analysis.llm.server_model","native.llm_connection.local_tab"]],
    ["external_api","External LLM API","A connection that sends requests to an external language-model provider.","Set the provider, model, and API key. Sent data and charges follow that provider’s terms.",["analysis.llm.external"]],
    ["request","Request input|Analysis request|Search request","Your request specifying the target, conditions, and desired result.","Check that the interpreted conditions match what you meant. Entering a request does not start analysis.",["analysis.step.request"]],
    ["interpretation_mode","Request LLM|Interpretation method","Selects how to connect to the language model that turns your request into analysis conditions.","Local means the connected server. With automatic selection, check the interpretation response for the model actually used.",["analysis.llm.heading"]],
    ["model_version","Model version|Reviewed model revision|Downloaded revision","Identifies the model file or published revision in use.","Files and terms can differ between revisions of the same model. Compare the reviewed revision with the downloaded revision.",["analysis.plan.model_version","setup.model.checked_revision","setup.model.actual_revision"]],
    ["license","License","Terms governing how a model may be used, modified, or distributed.","Check the original terms and model revision. App registration or a server label does not grant permission for every use.",["analysis.plan.license","setup.model.license"]],
    ["commercial_use","Commercial use","Using a model in business, such as a product for sale or a paid service.","Model, data, and base-model terms may differ. Check the server information and original terms; missing information does not mean permission.",["analysis.plan.commercial","setup.model.commercial"]],
    ["model_source","Model source|Source type","The repository or file location a model comes from.","Check its source and revision. Finding or registering a model does not complete deployment to the server.",["setup.model.source"]],
    ["model_candidate","Model candidates","Models being considered for your request.","Review compatibility, role, and license before choosing. A listed candidate may not run on the current server.",["te.model.candidate"]],
    ["compatibility","Compatibility|Environment check","Information about whether a model, runtime, and device can work together.","A passed check still needs real execution and memory checks. The app PC and analysis server may have different environments.",[]],
    ["runtime","Runtime|Execution target","The device and software environment that run models and process video.","It may differ from the PC displaying the app. Choosing a label does not install models or runtime software.",["analysis.prepare.item.runtime"]],
    ["memory","RAM|Memory","Space used by running programs and models to hold data temporarily.","This differs from disk space. Models, inputs, and buffers share it, so model file size alone cannot establish whether a task will fit.",[]],
    ["vram","VRAM|GPU memory","Memory the GPU uses for models and computation data.","Some devices share memory between CPU and GPU. Check available GPU memory together with system memory.",[]],
    ["oom","OOM|Out of memory","A state where the task needs more memory than is available.","A model or task may stop. Consider a smaller model or input, or a shorter buffer, and check actual memory use.",[]],
    ["model_loading","Model loading","Reading model files into memory to prepare for computation.","This differs from having the files installed. A responding service, a loaded model, and active inference are different states.",[]],
    ["quantization","Quantization","Reducing the numeric representation of a model to lower its size and memory use.","Results and runtime support can vary by method. Review the model revision and measured conditions as well as file size.",[]],
    ["generation_speed","Generation speed","The number of tokens a language model generates per second.","Tokens are not characters. This also differs from video-analysis FPS and total request time.",[]],
    ["disk_space","Required disk space","Storage space needed to prepare model files and runtime software.","This differs from runtime memory. Downloads and installation may also need temporary-file space.",[]],
    ["input_size","Input size","The image height and width passed to the model.","It may differ from the original image. A fixed-size engine may need a new conversion rather than a changed setting.",[]],
    ["adapter","Adapter|Card adapter","Connects a model’s inputs and outputs to the shared execution rules.","The adapter must fit the model family. Registering a file is separate from adding support for a new family.",[]],
    ["model_family","Model family","A group of models sharing input/output specifications or execution methods.","It needs compatible files and adapters. Changing a label does not make a model run as another family.",[]],
    ["preprocess","Preprocessing","Adjusting an image’s size, color order, pixel range, or other properties for a model.","It must match the model’s training and conversion settings. Different preprocessing can change results on the same image.",[]],
    ["detection_threshold","Detection threshold","The lowest detection score kept as a target candidate.","A higher threshold keeps fewer candidates and may miss targets. Scores do not guarantee accuracy; review the changed plan.",["analysis.plan.score"]],
    ["detection_confidence","Detection confidence","The score threshold used to accept detections.","It is not a probability that a result is correct. Raising it removes lower-scoring candidates; lowering it may add candidates and false detections.",["settings.confidence"]],
    ["attribute_verifier","Attribute verifier","An extra model step that checks some attribute conditions again.","Use it only when the server supports it. Enabling or disabling it changes the model configuration, so review a new plan.",["analysis.plan.verifier"]],
    ["open_vocabulary","Open-vocabulary detection|Open vocabulary","A way to find objects named in text beyond a fixed target list.","Accepting a name does not mean every object can be found. Check server support, scores, and evidence together.",["analysis.block.detect.open"]],
    ["attributes","Attribute conditions","Conditions one target must satisfy, such as color or clothing.","All conditions are checked on the same target. A hat on one person and a jacket on another are not combined into a match.",[]],
    ["precision","Measured precision","The share of positive predictions that were correct in a separate evaluation.","It is not accuracy on this input or the share of all targets found. Check the evaluation data and scope.",["analysis.quality.precision"]],
    ["decision_score","Decision score","A value a model calculates when comparing a target with a condition.","Scores mean different things across models. Do not treat a score alone as a probability of correctness; check its threshold and evaluation evidence.",[]],
    ["unmeasured","Not measured","No separate evaluation evidence is available for this judgement.","A returned result does not establish accuracy. Distinguish evidence for each condition from the result itself.",["analysis.quality.unmeasured"]],
    ["tracking","Object tracking|Track video targets","Linking a target’s position across video frames.","Occlusion or re-entry can give the same target a new ID. A tracking ID does not identify a person.",["analysis.block.track.video"]],
    ["track_count","Distinct track count","The number of different tracking IDs created in the video.","One target can receive several IDs after occlusion or re-entry. This differs from unique-object count and appearance count.",[]],
    ["appearance_count","Appearance count","A count based on intervals in which a target appears in the video.","Rules for joining interrupted intervals affect the count. Distinguish it from the number of different objects.",[]],
    ["appearance_relink","Appearance relinking","Comparing color and image features to reconnect interrupted tracks.","It can join different lookalikes or split one target. It does not establish identity.",[]],
    ["aggregate_count","Count matches|Aggregation","Counting matching targets or intervals according to the task’s rules.","Image-object count, track count, and appearance count differ. Check what the plan counts.",["analysis.block.aggregate.count","analysis.request.count"]],
    ["source_fps","Source frame rate","The number of frames per second in the original video.","This differs from model processing speed. A high source rate does not mean every frame is analyzed.",["analysis.input.fps"]],
    ["sampling_rate","Video sampling rate|Sampling FPS","How many video frames per second are selected for analysis.","This differs from playback rate. A frame limit can reduce the actual samples; check the processed range.",[]],
    ["tracking_overlap","Tracking overlap threshold|IoU threshold","A threshold comparing overlap between an earlier and a new target box.","A higher threshold may make tracks harder to link. This does not compare appearance or faces to identify a person.",[]],
    ["max_gap","Maximum tracking gap","How long an existing track is kept when detection is briefly lost.","A longer absence can create a new track. This setting does not guarantee unique-object counts.",[]],
    ["min_frames","Minimum observed frames","The number of observed frames a track needs to remain in the results.","Brief appearances may be excluded. This uses analyzed frames rather than all source frames.",[]],
    ["max_samples","Maximum sampled frames","The plan’s limit on the number of video frames analyzed.","Long videos may use wider sampling intervals. Check the actual frame count and processed range in the results.",[]],
    ["server_file","File path on the server","The full location of a file the connected analysis server can read.","A server on another PC has different paths. Upload a file from this PC with the picker; use a path only for a file already on the server.",["analysis.input.server_path"]],
    ["capture_session","Capture session","A server task that collects screen or camera frames.","The app PC and server PC may differ. Stopping capture and stopping analysis are separate actions.",[]],
    ["quick_answer","Quick answer","A separate task sending selected input and a question to an external vision-language model.","It runs after you review the sent content and estimated cost and agree. It does not automatically change existing analysis or tracking.",[]],
    ["reference_image","Reference image|References","Separate material used to compare a target object or person.","It differs from the analyzed input. Review search candidates yourself; person comparison needs separate registration and consent.",["route.references.title","analysis.prepare.route.references"]],
    ["identity","Person comparison","An optional feature comparing face features with registered references.","It requires separate consent and server support. Lookalikes or small faces can cause mistakes or unknown results; it does not establish real identity.",["route.identity.title","analysis.view.identity","te.identity.identification","te.view.identity","analysis.prepare.route.identity"]],
    ["run_id","Run ID","A server identifier distinguishing one analysis run.","Repeating the same request may create a different run. Compare IDs when linking results and processing records.",["analysis.run.id"]],
    ["partial_result","Partial result","A result obtained before the entire task finishes.","It covers only the processed portion. Check completion status rather than treating it as the result for the whole input.",["analysis.results.partial"]],
    ["execution_chain","Execution chain","A configuration defining model roles, order, and execution conditions.","A saved configuration may differ from the running one. Check application status and the run’s start record.",["route.chain.title"]],
    ["preset","Preset|My presets","A saved configuration of model roles and choices for reuse.","Check it against the current server and model revisions after loading. Loading a preset does not run it.",[]],
    ["api","API","Rules for programs to exchange requests and results.","The analysis server API and external LLM API are separate connections, each with its own address and authentication.",[]],
    ["mcp","MCP","A shared protocol that lets an LLM discover and call app or server tools.","Available actions depend on connected tools and permissions. Enabling MCP alone does not install models or run analysis.",[]],
    ["new_analysis","New analysis","Start analysis from a photo, video, camera, or screen.","Choose input, review the request and plan, then start explicitly. Navigation alone does not run analysis.",["route.photo-tasks.title"]],
    ["activity","Activity","View the current analysis, capture, and block processing records.","Cancelling analysis and stopping capture are separate. A command with a lost response is checked by its record, not automatically resent.",["route.activity.title"]],
    ["analysis_results","Analysis results","View results and evidence attached to the same run ID.","Previous runs, additional checks, and quick external-AI answers are separate. Device discoveries are a different record.",["route.analysis-results.title","analysis.view.results"]],
    ["device_discoveries","Device discoveries","Scenes reported by the device-search engine.","These are separate from common-analysis results. Old records do not describe the current run or establish its accuracy.",["route.results.title"]],
    ["command_id","Command ID|Processing record","An identifier for one server request and the record of its processing.","Use the ID to check a lost response. No receipt record does not mean the task stopped; the app does not automatically rerun it.",["te.command.id"]],
    ["safe_evidence","Face-blurred copy|Save protected evidence","A separate evidence image covering detected faces and person heads.","Check the server’s masking information and the received file fingerprint before saving. Missed people can remain, so complete anonymization is not guaranteed.",[]],
    ["screen_region","Screen region","A rectangular region of the connected server’s screen to capture.","Select it by dragging in the preview. Coordinates on a remote server may differ from those on the app PC.",[]],
    ["detector_type","Detector type","The model method used to locate targets in an image.","Fixed-vocabulary detection uses a target list; open-vocabulary detection uses English names. Check server support and the new plan.",[]],
    ["server_improvement_records","Server improvement records","Additional-check records saved on the connected analysis server.","Records from this app and external MCP tools can appear together. Viewing them does not rerun a check or change the original result.",[]],
    ["improvement_interrupted","Improvement interrupted","An additional check that did not finish, for example after a server restart.","It is not resent automatically. Review the original result and remaining records; a new check requires reviewing its method and cost again.",[]],
    ["raw_crop","Unannotated crop","A target-region image without overlaid detection boxes or text.","Check that it belongs to the same run, input, frame, and object before fetching it. It is the selected region, not the whole original image.",[]],
    ["english_target_name","Target name in English","An English common noun for an object outside the fixed target list.","For example, use tumbler. The direct form does not translate; a language-model request can organize the English target name.",[]],
    ["improve_unknown","Improve an unknown result","An optional check for a condition the original analysis could not judge.","Choose external AI or a manual answer. Reviewing methods does not run the check; the original result remains available.",[]],
    ["external_vlm","External VLM|Recheck with external AI","Sends a target crop and question to an external language model that can view images.","Images leave the server for the provider and API charges may apply. Review evidence and estimated cost, then consent before running.",[]],
    ["improvement_records","Improvement records","Additional-check records kept separately from the original result.","External-AI answers, application status, and manual answers are distinct. A no or unknown answer does not arbitrarily replace the original judgement.",[]],
    ["calibration_data","Calibration data","Labelled examples used when measuring decision thresholds again.","A manual answer and target image are saved to the analysis server. Row count does not guarantee distinct samples or start remeasurement.",[]],
    ["image_video_analysis","Photo and video analysis|Photo analysis|Video analysis","Find or count targets in photos or saved video.","Register the file, review the request and plan, then start. Server capabilities define support; common analysis and device search use separate paths.",[]],
    ["color_ratio","Color ratio","The share of a target region covered by the requested color.","It is a heuristic rather than a probability. Lighting and monochrome video affect it.",[]],
    ["search_only","Search only","A model candidate whose information can be reviewed but cannot be installed or run by this runner.","Only supported HF execution formats can currently be registered. A Kaggle or Roboflow search result does not establish runnable support.",[]],
    ["representative_time","Representative time|Representative frame","A video frame the server selected to illustrate a track.","Time starts at zero in the video. This is not necessarily first appearance or the whole appearance interval; fetch evidence to view that frame.",[]],
    ["decision_threshold","Decision threshold","The score threshold the server uses to judge a condition.","Thresholds can differ by condition. Raising one may reduce false positives while missing valid targets.",[]],
    ["untrusted_measurement","Insufficient evaluation evidence","A separate evaluation did not establish a dependable threshold for this condition.","The server leaves this judgement unknown rather than forcing a true or false result.",[]],
    ["local_fallback","Local fallback","Request interpretation used the connected server’s model after an external LLM request failed.","Check the actual model and fallback reason. This does not select or install a replacement local model.",[]],
    ["server_photo","Photo on server PC","A photo stored on the PC running the connected analysis server.","A different server PC cannot read this PC’s path. Use the photo picker to upload a file from this PC.",[]],
    ["command_check","Command receipt check","Checks whether the server received a run or stop request.","A lost response does not automatically create another run. Reusing the same command when retrying helps prevent duplicate execution.",[]],
    ["task_documents","Task documents","Inspect requests, plans, runs, and results in the common document format.","Examples are synthetic interface samples. Opening examples or validating JSON does not run a model or analysis.",["route.task-documents.title"]],
    ["schema_validation","Format validation","Checks whether JSON has the required fields and data types for the shared format.","Valid formatting does not establish cross-document consistency, runnable model support, or result accuracy.",[]],
    ["strict_conditions","Strict conditions","Applies every requested condition to the same target.","An uncheckable condition remains unknown rather than being forced into a non-match.",[]],
    ["unknown_reason","Unknown reason","Why a condition could not be judged, such as occlusion or unreliable text reading.","This differs from a missing target or a condition known to be false.",[]],
    ["search_correction","Search correction","Rechecks alarm scenes and tests a proposed change to search conditions.","User labels are considered first. The test checks false and true detections in the sample; applying a change briefly restarts analysis.",[]],
    ["upper_reports","Detailed reports|Detailed reports per hour","The server LLM’s detailed explanation of an alarm.","A value of zero turns off per-alarm detailed reports while keeping detection records. Reports beyond the cap are skipped.",[]],
    ["summary_reports","Summary report|Summary report interval","A report combining alarms from a period of time.","Set the interval to zero to disable automatic summaries. When new alarms exist, a summary can also be requested explicitly.",[]],
    ["body_exclusion","Wearer body exclusion ratio","A setting for excluding the camera wearer’s own body from a body-worn camera image.","Use a ratio from 0.01 to 0.3, or leave it empty to disable it. Review the scene before choosing.",[]],
    ["server_llm_roles","Server LLM roles","Server language models assigned to jobs such as interpretation, alarm descriptions, and correction.","These differ from the app chat model. Environment variables take priority over the server settings file.",[]],
    ["installation_pack","Installation configuration","A configuration combining the desktop app with an analysis server on this PC.","A server can be added without replacing the app. Installation and GPU/model runnability must be checked separately.",[]],
    ["auto_port","Automatic port|Automatic port allocation","Lets the installer choose an unused port for the server.","It does not take an existing server’s port. Installation records help the app find the address; manual configuration is also available.",[]],
    ["interpretation_server","Request interpretation server","The server that turns your sentence into search conditions.","It may run on a different PC from the app. Its local model may differ from the model on the video-analysis device.",[]],
    ["device_sllm","Analysis-device sLLM","A language model describing video findings in short sentences.","It is separate from request interpretation. A single device may also share one model between both jobs.",[]],
    ["prepare_on_demand","Prepare when needed","Prepares the sLLM shortly before starting a task that needs it.","Initial model loading takes time. Save the desired mode, then review the changes to apply on the server.",[]],
    ["prepare_on_connect","Prepare on connection","Prepares the selected sLLM after connecting to the server or analysis device.","The prepared model uses memory. Applying this mode can immediately prepare the required model.",[]],
    ["manual_start","Start manually","Leaves sLLM startup to the user rather than starting it automatically.","Use this for a service managed elsewhere. Selecting this choice alone does not change the running server’s mode.",[]],
    ["idle_shutdown","Idle shutdown time","How long to wait after all tasks using the sLLM have finished.","Zero minutes means no automatic shutdown. Apply the setting on the server; models used elsewhere and externally managed services need separate handling.",[]],
    ["help_delay","Help delay","How long to hover over a term before its explanation appears.","The default is 1.5 seconds; choose 0.5 to 10 seconds. Device-connection help uses the same setting. F1 opens help immediately.",[]],
    ["hugging_face","Hugging Face|HF search results|Hugging Face","A repository where models from many developers can be found.","Download popularity does not establish accuracy for this request or compatibility with this device.",[]],
    ["pc_library","PC library","Remembers the location and basic information of model files selected on this PC.","It does not copy or run the originals. To use a model on the server, transfer its file and register it there.",[]],
    ["model_combination","Model combination check","Checks whether the chosen layers and models are supported before deployment.","It checks configuration and roles. Engine build success and avoiding memory exhaustion need separate checks.",[]],
    ["resource_evidence","Execution records and resource use|Measured execution resources","Records of executed code, input, approved settings, and device resource use.","Usage is sampled for the whole device. Per-model usage and momentary peaks need separate measurements.",[]],
    ["camera_node","Camera node","A camera device sends video while another PC performs analysis.","If another search on the camera device uses the same camera, stop that search first.",[]],
    ["deployment_cancel","Cancel deployment","Asks the server to stop an ongoing model preparation, transfer, or build.","Cancellation may not be immediate. Once changes are being committed, cancellation is unavailable; wait for the result.",[]],
    ["model_draft","Model configuration draft","A design in which CV and sLLM blocks can be added or replaced before device application.","Moving or removing draft blocks does not change the server. Review the draft and final execution approval before deployment.",[]],
    ["recent_calls","Recent call count","How often the runner called this model in the recent measurement interval.","A call within 15 seconds indicates recent activity, not computation on the current frame. Disconnected data is not a current status.",[]],
    ["cancel_next_step","Cancel next step","Stops a deployment or search-start step the app has not yet sent.","Accepted server operations may continue, so check their command results. Confirm search stopping separately.",[]],
    ["runner_values","Runner-applied values","Model settings the runner reported when this run began.","Compare them with the start record and saved settings. They are not live GPU residency or per-frame measurements.",[]],
    ["default_model","(default)|Default model choice|(default)","Keeps the model configured on the analysis device unless you choose another.","A device without a configuration uses the provided default CV and sLLM cards. Deployment follows execution-plan review.",[]],
    ["memory_estimate","Estimated memory and current use|Estimated deployment memory","A memory-use range estimated from model files and additional layers.","It is not a measured peak and does not prevent exhaustion. Current use includes existing models, so do not simply add the two figures.",[]],
    ["model_state","Per-model inference state","Whether one model is computing, waiting, failed, or has an unknown status.","A conditional model may not run even while the runner is active. Unknown does not mean stopped or failed.",[]],
    ["tensor_spec","Input/output specification|Input tensor|Output tensor","Names, sizes, and data types of the multidimensional data a model accepts or returns.","Distinguish card declarations, conversion outputs, and device validation. A specification does not mean the model is loaded.",[]],
    ["normalization","Input normalization","Adjusts pixel ranges or statistics to the form a model expects.","False means normalization is disabled; it differs from missing information.",[]],
    ["embedding_dimension","Embedding dimension","The length of a numeric vector representing an image or sentence.","Equal length does not establish that vectors from different models are compatible.",[]],
    ["decision_combination","Decision combination","How judgements from several stages are joined using groups, scores, and rules.","Record changes to combination rules as well as model changes when comparing experiments.",[]],
    ["onnx_opset","ONNX opset|ONNX opset","The operator specification version used by an ONNX file.","The conversion tool and runtime must support the operations in this version.",[]],
    ["model_hash","Model hash","A fingerprint distinguishing the contents of a model artifact.","A conversion artifact’s hash alone does not establish that the running engine was built from that same file.",[]],
    ["temperature","Temperature","A generation setting that adjusts how a language model chooses its next token.","Support varies by provider and model. If the server does not supply the value, the app shows no information.",[]],
    ["output_tokens","Maximum output tokens","The upper limit on the length of the model’s generated output.","Tokens are not characters. The app does not guess a value the server has not supplied.",[]],
    ["panel_sizes","Panel sizes","The space occupied by navigation, the LLM assistant, and the bottom activity panel.","Resize the dividers by dragging or using arrow keys. This differs from zoom; app settings can restore the default layout.",["settings.panels"]],
    ["server_tools","Server tools","Opens server-provided video analysis, logs, review, and device controls in app tabs.","Use role suggestions or search to find tools. Running or saving requires enabling the server tools in connection settings.",["route.tools.title","features.engine.tools"]],
    ["result_interpretation","Result interpretation","Sends the displayed recent CV report and model configuration to an LLM for interpretation.","It can share the chat connection or use a separate one. Automatic server reports and device sLLMs use server settings.",[]],
    ["detail_steps","Detailed steps","Smaller tasks within a larger stage.","Expand or select them to navigate. Selecting a step does not execute or complete it.",[]],
    ["experiment_question","Experiment question","The question describing what to compare and what difference to observe.","Record model replacement, processing time, and execution-condition effects as well as accuracy.",[]],
    ["baseline","Baseline conditions","A saved starting point for comparing requests, domains, models, and chains.","It is a copy of values received by the app. It does not freeze the video revision or engine files.",[]],
    ["variant","Variant conditions","A copied baseline with planned changes for comparison.","Saving a variant does not change the actual model or chain. Apply changes in the appropriate screen before observing.",[]],
    ["observation","Execution observation","A record of the search ID, generation, configuration, and recent reports.","Fields can come from different query times, so they may not represent the exact same instant.",[]],
    ["experiment_notes","Experiment notes","App storage for experiment questions, baselines, variants, and observations.","Notes are separated by connected server and can be exported as JSON. They differ from the server’s experiment history.",["route.experiments.title"]],
    ["client","Client","The program sending requests to the server and showing results: here, the desktop app.","The app PC and the video-processing device may be different.",[]],
    ["tls","TLS|TLS","Technology that encrypts communication and uses certificates to check a server’s identity.","Used by HTTPS connections. Check server authentication settings and certificates.",[]],
    ["server_address","Server connection method|Server address","The location and connection method for the Efantas server the app queries.","This differs from the server’s own connection to the video-processing device.",[]],
    ["embedded","Embedded device","A compact computer designed for tasks such as video processing.","You can operate the app on a PC and process video elsewhere. Supported models and runtimes vary by device.",[]],
    ["ssh","SSH|SSH","An encrypted way to connect to another device.","It needs a server address, login, key, and identity check. The app’s SSH tunnel differs from the server’s SSH connection to a device.",[]],
    ["tunnel","Tunnel","A connection that exposes a remote server through an address on this PC.","An SSH tunnel created by the app closes with the app window. Externally created tunnels are managed separately.",[]],
    ["local","Local|Loopback","The PC where the app runs, commonly addressed as localhost or 127.0.0.1.","A server on another device needs a remote address or a tunnel to be reached through this PC.",[]],
    ["port","SSH port|Connection port|Remote API port|Server port","A number distinguishing services on one device.","The SSH service port and Efantas server port are separate.",[]],
    ["lan","LAN|LAN","A network connecting devices through a local router or switch.","Being on the same network does not establish access permission. An SSH connection can use the device’s local network address.",[]],
    ["vpn","VPN|VPN","A connection joining distant devices to a private network.","After connecting the VPN, specify how to reach the Efantas server and its address.",[]],
    ["https","HTTPS|HTTPS","An HTTP connection using encryption and a certificate to check the server.","It needs server authentication and TLS support. The app currently stores only a draft for direct connections of this type.",[]],
    ["mobile","Mobile|Tablet","A portable device such as a phone or tablet.","Using it as video input and running AI on it are different tasks; each needs server and runtime support.",[]],
    ["domain","Domain","A task area grouping targets and judgement rules.","A selection is used for the next request draft. It does not immediately change a running search.",["route.domains.title"]],
    ["base_model","Base model","The original model a derived model starts from.","Check compatibility with the base model when using fine-tuned or adapter models.",[]],
    ["active_setting","Active setting","A saved choice to enable a model or chain item.","Enabled describes configuration. Check application status and run records for actual execution.",[]],
    ["application_target","Application target","The targets or stages to which a model’s judgements apply.","Changing the scope can change which detections are passed to later models.",[]],
    ["default_detector","Default detector","The main detection model in the execution chain.","Review its assignment together with enabled auxiliary models.",["analysis.prepare.item.detector"]],
    ["execution_condition","Execution condition","A condition determining when a chain item runs.","An enabled item may skip frames when its condition is not met.",[]],
    ["minimum_height","Minimum target height","The minimum detection-box height accepted in the processed video.","A higher value excludes small targets. Distant targets also appear small.",[]],
    ["maximum_fps","Maximum FPS","The upper frame-processing rate while active.","A higher value can increase device load. Actual speed depends on the video, models, and device.",[]],
    ["idle_fps","Idle FPS","The frame-processing rate while idle.","A lower value can reduce load but increase the time before reacting to a new target.",[]],
    ["targets_per_frame","Judgements per frame|Targets per frame","The limit on targets receiving later checks in one frame.","A larger limit checks more targets but increases processing time and device load.",[]],
    ["auxiliary_mode","Auxiliary judgement mode","How auxiliary models are used after the initial detection.","Check the chosen mode and device support. A saved choice does not establish successful execution.",[]],
    ["auxiliary_settings","Auxiliary settings","Configuration for extra checks after initial detection.","Compare the PC request, saved device values, and run-start record in configuration status.",[]],
    ["report_priority","Report priority","The order in which results are handled for reporting.","This is the policy queried from the server. Displaying it does not change the policy.",[]],
    ["integrated_install","Integrated installation","Prepares the desktop app and common analysis tools together.","Choose the analysis device in the app. GPU setup for PC analysis is prepared when first needed; drivers are not installed automatically.",[]],
    ["analysis_environment","Analysis environment|Prepare this device","Prepares programs and connections to analyze video on the selected device.","Existing installation and connection settings are reused. Readiness does not automatically start a camera or search.",["analysis.prepare.item.runtime"]],
    ["video_source","Video source|Camera|Video to use","The camera or video file supplying the analysis input.","This PC and the connected device have different input locations. Choosing a local file does not by itself transfer it to a remote device.",["capture.camera"]],
    ["engine","Engine","A model execution file used for inference on a device.","It must match the target and runtime. A configured path does not establish that loading succeeded; check execution records.",[]],
    ["configuration_id","Configuration ID","A value distinguishing a saved or executed configuration.","Compare PC, device, and run-start values to check whether the same configuration was used.",[]],
    ["search_generation","Start-record generation|Search generation","A number distinguishing separate search executions.","Different generations belong to different runs; do not combine their records as one result.",[]],
    ["import_policy","Import policy","Rules for bringing model files into the system.","Check that the source and intended environment meet this policy.",[]],
    ["zoom","Zoom","The scale of text and interface elements inside the app.","It changes only the display, not the analysis video’s resolution or model settings.",["settings.zoom"]]
  ];
  const glossary = new Map(), byId = new Map();
  definitions.forEach(([key, fallbackNames, meaning, effect, labels]) => {
    const definition = {key, meaning, effect};
    byId.set(key, definition);
    const aliases = root.EfantasLocaleCatalog?.messages['help.terms.'+key+'.aliases'];
    const names = [...new Set([aliases?.ko, aliases?.en, fallbackNames].filter(Boolean).flatMap(value=>value.split('|')))];
    names.forEach(name=>glossary.set(name,definition));
    labels.forEach(label=>{for(const language of ['ko','en']){const name=root.EfantasLocaleCatalog?.messages[label]?.[language];if(name)glossary.set(name,definition);}});
  });
  // Preserve catalog-label aliases by identity, independent of translated spelling.
  for (const [label, termId] of [["settings.confidence","detection_confidence"],["settings.zoom","zoom"],["analysis.llm.heading","interpretation_mode"],["analysis.plan.score","detection_threshold"],["analysis.plan.verifier","attribute_verifier"],["analysis.input.fps","source_fps"],["analysis.quality.precision","precision"],["analysis.run.id","run_id"],["analysis.plan.license","license"],["analysis.step.confirm","interpretation"],["analysis.view.results","analysis_results"],["route.photo-tasks.title","new_analysis"],["route.activity.title","activity"],["route.task-models.title","models"],["route.preparation.title","preparation"],["route.references.title","reference_image"]]) {
    const name = root.EfantasLocaleCatalog?.messages[label]?.en;
    if (name && byId.has(termId)) glossary.set(name, byId.get(termId));
  }
  const pattern = new RegExp([...glossary.keys()].sort((a,b)=>b.length-a.length)
    .map(name=>name.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'), 'g');
  const selector = 'label, dt, th, summary, [data-help-label]';
  let enabled = false, active = null, timer, leaveTimer, visible = false, dismissed = false;
  const bubble = document.createElement('div');
  bubble.id = 'term-help-tooltip'; bubble.className = 'term-help-tooltip'; bubble.setAttribute('role', 'tooltip');
  bubble.setAttribute('popover', 'manual'); bubble.hidden = true;
  document.body.append(bubble);

  function decorate(container) {
    const labels = [...container.querySelectorAll(selector)];
    if (container.matches?.(selector)) labels.unshift(container);
    labels.forEach(label => {
      if (label.closest('.term-help-word, #term-help-tooltip, [data-no-term-help], [data-preserve-text]')) return;
      const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) {
        if (!walker.currentNode.parentElement.closest('.term-help-word, [data-no-term-help], [data-preserve-text], input, textarea, select, option, svg, code, small')) nodes.push(walker.currentNode);
      }
      nodes.forEach(node => {
        const text = node.nodeValue, matches = [...text.matchAll(pattern)];
        if (!matches.length) return;
        const fragment = document.createDocumentFragment(); let from = 0;
        matches.forEach(match => {
          fragment.append(text.slice(from, match.index));
          const word = document.createElement('span'); word.className = 'term-help-word'; word.dataset.term = match[0];
          word.textContent = match[0];
          const fill = document.createElement('span'); fill.className = 'term-help-fill'; fill.setAttribute('aria-hidden', 'true'); fill.dataset.label = match[0]; word.append(fill);
          // Keep ordinary button/link activation and label-to-input behavior intact.
          word.tabIndex = enabled && !label.closest('button, a, summary') ? 0 : -1;
          fragment.append(word); from = match.index + match[0].length;
        });
        fragment.append(text.slice(from)); node.replaceWith(fragment);
      });
    });
  }
  function hide() {
    clearTimeout(timer); clearTimeout(leaveTimer);
    if (bubble.matches(':popover-open')) bubble.hidePopover();
    bubble.hidden = true; visible = false;
    if (bubble.parentElement !== document.body) document.body.append(bubble);
    active?.removeAttribute('aria-describedby');
  }
  function cancel() { hide(); active = null; dismissed = false; }
  function valid() {
    return enabled && active?.isConnected && glossary.has(active.dataset.term)
      && !active.closest('dialog:not([open])') && active.getClientRects().length > 0;
  }
  function show() {
    if (!valid() || dismissed) { cancel(); return; }
    const definition = glossary.get(active.dataset.term);
    const meaning = definition.key ? root.EfantasLocale?.t('help.terms.'+definition.key+'.meaning',{},definition.meaning) ?? definition.meaning : definition.meaning;
    const effect = definition.key ? root.EfantasLocale?.t('help.terms.'+definition.key+'.effect',{},definition.effect) ?? definition.effect : definition.effect;
    const partial = root.EfantasLocale?.language?.() === 'en' && !definition.key;
    const footer = root.EfantasLocale?.t('help.footer',{},"Esc to close · Turn help off in app settings") ?? 'Esc to close · Turn help off in app settings';
    bubble.replaceChildren();
    const content = [['strong', active.dataset.term], ['p', meaning], ['p', effect]];
    if(partial)content.push(['small',root.EfantasLocale?.t('help.partial',{},'This explanation is currently available in Korean.') ?? 'This explanation is currently available in Korean.']);
    content.push(['small',footer]);
    for (const [tag, value] of content) {
      const el = document.createElement(tag); el.textContent = value; bubble.append(el);
    }
    // A modal dialog makes outside nodes inert. Keep the popover in its subtree.
    (active.closest('dialog') || document.body).append(bubble);
    bubble.hidden = false; bubble.showPopover(); visible = true;
    const r = active.getBoundingClientRect(), b = bubble.getBoundingClientRect();
    bubble.style.left = Math.max(8, Math.min(r.left, innerWidth-b.width-8)) + 'px';
    bubble.style.top = Math.max(8, Math.min(r.bottom+8+b.height <= innerHeight-8 ? r.bottom+8 : r.top-b.height-8, innerHeight-b.height-8)) + 'px';
    active.setAttribute('aria-describedby', bubble.id);
  }
  function start(word) {
    if (!enabled || !word || !glossary.has(word.dataset.term)) return;
    clearTimeout(leaveTimer);
    if (word === active) return;
    cancel(); active = word;
    const began = performance.now();
    const complete = () => {
      const remaining = delay - (performance.now()-began);
      if (remaining > 0) timer = setTimeout(complete, remaining); else show();
    };
    timer = setTimeout(complete, delay);
  }
  function leave() {
    clearTimeout(timer);
    if (visible) leaveTimer = setTimeout(cancel, 180); else cancel();
  }
  function wordOf(target) { return target?.closest?.('.term-help-word'); }
  document.addEventListener('pointerover', e => { const word = wordOf(e.target); if (word !== wordOf(e.relatedTarget)) start(word); });
  document.addEventListener('pointerout', e => {
    if (wordOf(e.target) === active && active && wordOf(e.relatedTarget) !== active && !bubble.contains(e.relatedTarget)) leave();
  });
  document.addEventListener('focusin', e => start(wordOf(e.target)));
  document.addEventListener('focusout', e => { if (wordOf(e.target) === active && active) leave(); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && active && !dismissed) { hide(); dismissed = true; e.preventDefault(); e.stopPropagation(); }
    else if (e.key === 'F1' && enabled && wordOf(e.target)) { e.preventDefault(); start(wordOf(e.target)); clearTimeout(timer); dismissed = false; show(); }
  }, true);
  bubble.addEventListener('pointerenter', () => clearTimeout(leaveTimer));
  bubble.addEventListener('pointerleave', cancel);
  document.addEventListener('app-locale-changed', cancel);
  root.addEventListener('hashchange', cancel);
  root.addEventListener('resize', cancel);
  root.addEventListener('blur', cancel);
  document.addEventListener('scroll', e => { if (!bubble.contains(e.target)) cancel(); }, true);
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancel(); });
  let delay = 1500;
  function setDelay(value) {
    const next = Number.isInteger(value) && value >= 500 && value <= 10000 ? value : 1500;
    if (delay !== next) cancel();
    delay = next; document.body.style.setProperty('--term-help-delay', delay+'ms');
  }
  function setEnabled(value) {
    enabled = value === true; document.body.dataset.termHelp = enabled ? 'on' : 'off';
    if (!enabled) cancel();
    document.querySelectorAll('.term-help-word').forEach(word => { word.tabIndex = enabled && !word.closest('button, a, summary') ? 0 : -1; });
  }
  new MutationObserver(records => {
    records.forEach(record => record.addedNodes.forEach(node => {
      if (node.nodeType === 1 && !node.closest('.term-help-word, #term-help-tooltip')) decorate(node);
    }));
    if (active && !valid()) cancel();
    else if (active && visible && active.getAttribute('aria-describedby') !== bubble.id) active.setAttribute('aria-describedby', bubble.id);
  }).observe(document.body, {subtree: true, childList: true, attributes: true, attributeFilter: ['open', 'aria-describedby']});
  root.EfantasTermHelp = { decorate, setEnabled, setDelay, get delay(){return delay;} };
  decorate(document); setEnabled(false);
})(globalThis);
