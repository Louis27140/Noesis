using UnityEngine;
using UnityEngine.AI;
using UnityEngine.InputSystem;

public enum AgentState { Idle, WalkToObject, PickUp, WalkToTarget, Place, Failed }

public class NoesisAgent : NoesisObject {
    private static readonly int _hashSpeed       = Animator.StringToHash("Speed");
    private static readonly int _hashMotionSpeed  = Animator.StringToHash("MotionSpeed");
    private static readonly int _hashIsThinking   = Animator.StringToHash("isThinking");

    private NavMeshAgent _nav;
    private Animator _animator;
    public AgentState State { get; private set; } = AgentState.Idle;

    public Transform carryHand;
    private NoesisMovable _carried;
    private string _carriedName;
    private Transform _target;
    private Vector3 _targetPosition;
    private Quaternion _targetRotation;
    private bool _useWorldTarget;
    private PendingMove _pendingMove;

    [Header("Debug")]
    public NoesisMovable testObject;
    public Transform testDestination;

    void Start() {
        _nav = GetComponent<NavMeshAgent>();
        _animator = GetComponentInChildren<Animator>();
    }

    public void MoveObject(NoesisMovable obj, Transform destination, PendingMove pending = null) {
        _target = destination;
        _useWorldTarget = false;
        _carried = obj;
        var noesisObj = obj.GetComponent<NoesisObject>();
        _carriedName = noesisObj != null ? noesisObj.displayName : obj.name;
        _pendingMove = pending;
        State = AgentState.WalkToObject;
        obj.PrepareForPickup();
        Vector3 nav = NearestNavPoint(obj.transform.position);
        Debug.Log($"[Agent] MoveObject → obj={obj.name} at {obj.transform.position} | nav={nav} | dest={destination.name} at {destination.position}");
        _nav.SetDestination(nav);
    }

    public void MoveObjectToPosition(NoesisMovable obj, Vector3 worldPos, Quaternion rotation, PendingMove pending = null) {
        _targetPosition = NearestNavPoint(worldPos);
        _targetRotation = rotation;
        _useWorldTarget = true;
        _carried = obj;
        var noesisObj = obj.GetComponent<NoesisObject>();
        _carriedName = noesisObj != null ? noesisObj.displayName : obj.name;
        _pendingMove = pending;
        State = AgentState.WalkToObject;
        obj.PrepareForPickup();
        Vector3 nav = NearestNavPoint(obj.transform.position);
        Debug.Log($"[Agent] MoveObjectToPosition → obj={obj.name} at {obj.transform.position} | nav={nav} | worldPos={worldPos} → _targetPosition={_targetPosition}");
        _nav.SetDestination(nav);
    }

    Vector3 NearestNavPoint(Vector3 pos) =>
        NavMesh.SamplePosition(pos, out NavMeshHit hit, 2f, NavMesh.AllAreas) ? hit.position : pos;

    void Update() {
        if (_animator != null) {
            float speed = _nav.velocity.magnitude;
            _animator.SetFloat(_hashSpeed, speed);
            _animator.SetFloat(_hashMotionSpeed, speed > 0.1f ? 1f : 0f);
        }

        if (Keyboard.current.backquoteKey.wasPressedThisFrame)
            MoveObject(testObject, testDestination);

        if (_nav.pathPending) {
            if (State != AgentState.Idle && State != AgentState.Place)
                Debug.Log($"[Agent] pathPending… state={State}");
            return;
        }

        if (State == AgentState.WalkToObject || State == AgentState.WalkToTarget)
            Debug.Log($"[Agent] {State} | remainingDist={_nav.remainingDistance:F3} | pathStatus={_nav.pathStatus} | velocity={_nav.velocity.magnitude:F2}");

        switch (State) {
            case AgentState.WalkToObject:
                if (_nav.pathStatus == NavMeshPathStatus.PathInvalid) {
                    Debug.Log($"[Agent] PathInvalid on WalkToObject");
                    Fail("Navigation impossible : chemin introuvable vers l'objet.");
                    break;
                }
                if (NavReached()) {
                    Debug.Log($"[Agent] Reached object {_carried.name} | agent pos={transform.position}");
                    _carried.PickedUpBy(this, carryHand);
                    State = AgentState.PickUp;
                }
                break;

            case AgentState.PickUp:
                Vector3 pickupDest = NearestNavPoint(_useWorldTarget ? _targetPosition : _target.position);
                Debug.Log($"[Agent] PickUp → navigating to {pickupDest} (useWorldTarget={_useWorldTarget})");
                _nav.SetDestination(pickupDest);
                State = AgentState.WalkToTarget;
                break;

            case AgentState.WalkToTarget:
                if (_nav.pathStatus == NavMeshPathStatus.PathInvalid) {
                    Debug.Log($"[Agent] PathInvalid on WalkToTarget");
                    _carried.Released();
                    _carried = null;
                    Fail("Navigation impossible : chemin introuvable vers la destination.");
                    break;
                }
                if (NavReached()) {
                    Debug.Log($"[Agent] Reached target | agent pos={transform.position} | carryHand={carryHand.position}");
                    _carried.Released();
                    if (_useWorldTarget) {
                        Vector3 resolved = NoesisPlacementUtils.ResolvePosition(_carried.transform, _targetPosition);
                        Debug.Log($"[Agent] Place (floor) → resolved={resolved}");
                        _carried.transform.SetPositionAndRotation(resolved, _targetRotation);
                    } else {
                        Vector3 placed = NoesisPlacementUtils.PlaceOnSurface(_carried.transform, _target);
                        Debug.Log($"[Agent] Place (surface) → surface={_target.name} at {_target.position} | placed={placed}");
                        _carried.transform.position = placed;
                        _carried.transform.localRotation = _target.localRotation;
                    }
                    _carried = null;
                    _useWorldTarget = false;
                    State = AgentState.Place;
                }
                break;

            case AgentState.Place:
                State = AgentState.Idle;
                SignalMove(true, $"{_carriedName} déposé avec succès.");
                break;
        }
    }

    void Fail(string reason) {
        State = AgentState.Failed;
        _useWorldTarget = false;
        SignalMove(false, reason);
    }

    void SignalMove(bool success, string message) {
        if (_pendingMove == null) return;
        _pendingMove.Response = new MoveResponseDto { success = success, message = message };
        _pendingMove.Signal.Set();
        _pendingMove = null;
    }

    public void SetThinking(bool thinking) { if (_animator != null) _animator.SetBool(_hashIsThinking, thinking); }

    bool NavReached() => _nav.remainingDistance < 0.3f && !_nav.pathPending;
}
