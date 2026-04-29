using System.Collections.Generic;
using System.Threading;

[System.Serializable]
public class InteractPayload
{
    public List<ActionDto> actions;
}

public class ActionDto
{
    public string id;
    public string action;
}

public class InteractableDto
{
    public string interactPrompt;
    public string currentState;
}

public class ObjectDto
{
    public string id;
    public string displayName;
    public string type;
    public string currentArea;
    public bool isInteractable;
    public bool isMovable;
    public List<InteractableDto> interactableComponents;
}

public class ResolveRequestDto
{
    public List<string> names;
}

public class ResolvedObjectDto
{
    public string name;
    public string id;
    public bool isMovable;
    public bool isInteractable;
    public List<InteractableDto> interactableComponents;
    public string currentArea;
}

public class RelationResultDto
{
    public string direction;
    public float distance;
}

public class PlaceNearPayload
{
    public string agentId;
    public string objectId;
    public string anchorId;
    public string direction;
    public float distance;
}

public class PendingAction
{
    public InteractPayload Payload;
    public ActionResponseDto Response;
    public ManualResetEventSlim SlimSignal = new(false);
}

public class PendingMove
{
    public ManualResetEventSlim Signal = new(false);
    public MoveResponseDto Response;
}

public class MoveResponseDto
{
    public bool success;
    public string message;
}

[System.Serializable]
public class ActionResponseDto
{
    public bool success;
    public string message;
    public List<ObjectDto> updatedObjects; // Optionnel : renvoyer l'état après action
}
