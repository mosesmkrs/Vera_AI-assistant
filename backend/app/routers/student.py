from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import QuestionLog, StudentConversation
from app.db.session import get_db
from app.generation.llm_client import LLMError, clarify_student_question
from app.services.answer_pipeline import AnswerResult, answer_question, assess_question
from app.validation.evidence import EvidenceAssessment

router = APIRouter(tags=["student"])
StudentContact = Annotated[str, Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class AskRequest(BaseModel):
    question: str | None = Field(default=None, min_length=1, max_length=5000)
    student_contact: StudentContact | None = Field(default=None, max_length=320)
    conversation_id: UUID | None = None
    question_confirmation: Literal["yes", "no"] | None = None

    @field_validator("question")
    @classmethod
    def question_must_contain_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("question must contain non-whitespace text")
        return value

    @model_validator(mode="after")
    def validate_turn(self) -> "AskRequest":
        if self.question_confirmation is not None:
            if self.conversation_id is None:
                raise ValueError("conversation_id is required when confirming a question")
            if self.question is not None:
                raise ValueError("omit question when confirming the reconstructed question")
        elif self.question is None:
            raise ValueError("question is required")
        return self


class CitationResponse(BaseModel):
    source_id: str
    document_id: str
    title: str
    authority_office: str
    effective_date: str
    excerpt: str


class AskResponse(BaseModel):
    answer: str
    evidence_status: Literal["not_checked", "sufficient", "insufficient", "conflicting"]
    escalation_reason: Literal["no_evidence", "conflicting_evidence"] | None
    escalated: bool
    confidence_score: float = Field(
        ge=0,
        le=1,
        description=(
            "Estimated answer support from the grounding check; zero when the answer "
            "is insufficient or escalated. This is distinct from retrieval ranking."
        ),
    )
    confidence_status: Literal["high", "medium", "low"]
    citations: list[CitationResponse]
    conversation_id: UUID | None = None
    next_step: Literal["answer", "clarify", "confirm_question", "complete"]


@router.post("/ask", response_model=AskResponse)
async def ask(
    request: AskRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AskResponse:
    if request.conversation_id is not None:
        conversation_query = select(StudentConversation).where(
            StudentConversation.id == request.conversation_id
        )
        if request.question_confirmation is not None:
            conversation_query = conversation_query.with_for_update()
        conversation = await session.scalar(conversation_query)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if conversation.state == "awaiting_question_confirmation":
            return await _handle_question_confirmation(request, conversation, session)
        if conversation.state == "awaiting_clarification":
            if request.question is None:
                raise HTTPException(status_code=422, detail="A clarification reply is required")
            return await _handle_clarification(request.question, conversation, session)
        if conversation.state == "awaiting_final_question":
            if request.question is None:
                raise HTTPException(status_code=422, detail="Your corrected question is required")
            return await _handle_clarification(
                request.question,
                conversation,
                session,
                final_restatement=True,
            )
        raise HTTPException(status_code=409, detail="Conversation is already complete")

    if request.question is None:
        raise HTTPException(status_code=422, detail="question is required")
    transcript = f"Student: {request.question}"
    assessment = await assess_question(session, request.question)
    if assessment.chunks:
        try:
            clarification = await clarify_student_question(
                transcript,
                chunks=assessment.chunks,
            )
        except LLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        if clarification.needs_clarification:
            clarification_question = _clarification_message(
                clarification.clarification_question or "Could you clarify what you mean?"
            )
            conversation = StudentConversation(
                original_question=request.question,
                transcript=f"{transcript}\nVera: {clarification_question}",
                state="awaiting_clarification",
                student_contact=request.student_contact,
            )
            session.add(conversation)
            await session.commit()
            await session.refresh(conversation)
            return _follow_up_response(
                clarification_question,
                conversation,
                next_step="clarify",
            )

    return await _answer_resolved_question(
        request.question,
        transcript,
        request.student_contact,
        session,
        evidence_assessment=assessment,
    )


async def _handle_clarification(
    student_message: str,
    conversation: StudentConversation,
    session: AsyncSession,
    *,
    final_restatement: bool = False,
) -> AskResponse:
    conversation.transcript = f"{conversation.transcript}\nStudent: {student_message}"
    conversation.clarification_turns += 1
    resolution_transcript = (
        f"Student: {student_message}" if final_restatement else conversation.transcript
    )
    try:
        clarification = await clarify_student_question(
            resolution_transcript,
            allow_follow_up=False,
        )
    except LLMError as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    resolved_question = clarification.resolved_question or conversation.original_question
    conversation.resolved_question = resolved_question
    await session.commit()
    return await _answer_resolved_question(
        resolved_question,
        resolution_transcript,
        conversation.student_contact,
        session,
        conversation=conversation,
        allow_question_confirmation=not final_restatement,
    )


async def _answer_resolved_question(
    resolved_question: str,
    transcript: str,
    student_contact: str | None,
    session: AsyncSession,
    *,
    conversation: StudentConversation | None = None,
    evidence_assessment: EvidenceAssessment | None = None,
    allow_question_confirmation: bool = True,
) -> AskResponse:
    try:
        result = await answer_question(
            session,
            resolved_question,
            student_contact,
            defer_escalation=conversation is not None and allow_question_confirmation,
            evidence_assessment=evidence_assessment,
        )
    except LLMError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if result.evidence_status == "sufficient":
        if conversation is not None:
            conversation.state = "complete"
            conversation.resolved_question = resolved_question
            await session.commit()
        return _response(
            result,
            conversation_id=None,
            next_step="answer",
        )

    if conversation is None:
        # For an initially clear question, the pipeline has already recorded
        # the unsupported request as escalated for staff review.
        return _response(
            result,
            conversation_id=None,
            next_step="complete",
        )

    if not allow_question_confirmation:
        conversation.state = "complete"
        conversation.resolved_question = resolved_question
        await session.commit()
        return _response(
            result,
            conversation_id=None,
            next_step="complete",
            display_answer=(
                "The question has been sent successfully for staff review."
                if result.escalated and result.evidence_status == "insufficient"
                else None
            ),
        )

    conversation.state = "awaiting_question_confirmation"
    conversation.resolved_question = resolved_question
    conversation.evidence_status = result.evidence_status
    conversation.escalation_reason = result.escalation_reason
    conversation.retrieval_confidence = result.retrieval_confidence
    evidence_message = (
        "Approved sources conflict, so I could not answer this reliably."
        if result.evidence_status == "conflicting"
        else "I could not find enough approved information to answer this reliably."
    )
    prompt = (
        f"{evidence_message} "
        f"I understood your question to be: \"{resolved_question}\". "
        "Is that what you meant? Reply yes to send this wording for staff review, "
        "or no and tell me what you meant."
    )
    conversation.transcript = f"{transcript}\nVera: {prompt}"
    await session.commit()
    await session.refresh(conversation)
    return AskResponse(
        answer=prompt,
        evidence_status=result.evidence_status,
        escalation_reason=result.escalation_reason,
        escalated=False,
        confidence_score=0.0,
        confidence_status="low",
        citations=[],
        conversation_id=conversation.id,
        next_step="confirm_question",
    )


async def _handle_question_confirmation(
    request: AskRequest,
    conversation: StudentConversation,
    session: AsyncSession,
) -> AskResponse:
    if request.question_confirmation is None:
        raise HTTPException(
            status_code=422,
            detail="Set question_confirmation to 'yes' or 'no'",
        )

    if request.question_confirmation == "no":
        conversation.state = "awaiting_final_question"
        correction_prompt = _clarification_message(
            "Please correct or restate your question so I can check what you meant."
        )
        conversation.transcript = (
            f"{conversation.transcript}\nStudent: No, that is not what I meant."
            f"\nVera: {correction_prompt}"
        )
        await session.commit()
        return _follow_up_response(
            correction_prompt,
            conversation,
            next_step="clarify",
        )

    question_text = conversation.resolved_question or conversation.original_question
    session.add(
        QuestionLog(
            query_text=question_text,
            student_contact=conversation.student_contact,
            retrieval_confidence=conversation.retrieval_confidence,
            answer_confidence=0.0,
            evidence_status=conversation.evidence_status or "insufficient",
            escalation_reason=conversation.escalation_reason or "no_evidence",
            escalated=True,
        )
    )
    conversation.state = "complete"
    await session.commit()
    return AskResponse(
        answer=f"Thanks for confirming. I have sent this question for staff review: {question_text}",
        evidence_status=conversation.evidence_status or "insufficient",
        escalation_reason=conversation.escalation_reason,
        escalated=True,
        confidence_score=0.0,
        confidence_status="low",
        citations=[],
        conversation_id=conversation.id,
        next_step="complete",
    )


def _follow_up_response(
    answer: str,
    conversation: StudentConversation,
    *,
    next_step: Literal["clarify", "confirm_question", "complete"],
) -> AskResponse:
    return AskResponse(
        answer=answer,
        evidence_status="not_checked",
        escalation_reason=None,
        escalated=False,
        confidence_score=0.0,
        confidence_status="low",
        citations=[],
        conversation_id=conversation.id,
        next_step=next_step,
    )


def _clarification_message(question: str) -> str:
    reminder = (
        "Please include any relevant context and be as specific as you can, "
        "such as the course, programme, date, or situation, so I can help accurately."
    )
    return f"{question.strip()} {reminder}"


def _response(
    result: AnswerResult,
    *,
    conversation_id: UUID | None,
    next_step: Literal["answer", "complete"],
    display_answer: str | None = None,
) -> AskResponse:
    return AskResponse(
        answer=display_answer or result.answer,
        evidence_status=result.evidence_status,
        escalation_reason=result.escalation_reason,
        escalated=result.escalated,
        confidence_score=result.confidence_score,
        confidence_status=result.confidence_status,
        citations=[CitationResponse(**citation.__dict__) for citation in result.citations],
        conversation_id=conversation_id,
        next_step=next_step,
    )
